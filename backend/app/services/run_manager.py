"""Persistent LangGraph run manager with server-generated threads, live progress tracking, and sanitized projections."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import re
import threading
import time
from typing import Any, Literal
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel

from app.agent.graph import build_scout_graph, export_graph_mermaid
from app.core.config import Settings, get_settings
from app.core.logging import redact_text
from app.schemas.agent import (
    ClarificationQuestion,
    ClarificationTurn,
    ConflictRecord,
    ExecutionStatus,
    GraphEdgeMeta,
    GraphNodeMeta,
    GraphTopologyResponse,
    NodeTimingRecord,
    PendingInterruptPayload,
    ResumeRunRequest,
    RunStatusResponse,
    SanitizedRunStateResponse,
    SearchPlan,
    SearchPlanResponse,
)
from app.schemas.brief import (
    ComputedMarketMetrics,
    ComputedMetricsResponse,
    EvidenceRegistryResponse,
    MarketBrief,
    MarketBriefResponse,
)
from app.schemas.jobs import JobPosting
from app.services.brief_synthesis import build_evidence_registry, render_brief_markdown
from app.services.jobs_provider import JobsProvider, QuotaTracker

logger = logging.getLogger(__name__)

_NODE_DISPLAY_META: dict[str, tuple[str, Literal["intake", "clarification", "planning", "retrieval", "analysis", "terminal"]]] = {
    "__start__": ("Start", "terminal"),
    "intake_hiring_request": ("Intake Request", "intake"),
    "validate_request": ("Validate Request", "intake"),
    "human_clarification": ("Clarify Ambiguity", "clarification"),
    "merge_user_answers": ("Merge Answers", "clarification"),
    "generate_search_plan": ("Generate Search Plan", "planning"),
    "review_search_plan": ("Plan Approval", "planning"),
    "validate_search_plan": ("Validate Plan", "planning"),
    "search_agent": ("LLM Search Agent", "retrieval"),
    "execute_jobs_api_tool": ("Jobs API Tool", "retrieval"),
    "normalize_and_deduplicate": ("Deduplicate", "retrieval"),
    "filter_relevant_postings": ("Filter Relevance", "retrieval"),
    "broaden_search": ("Broaden Search", "retrieval"),
    "prepare_analysis_batches": ("Prepare Batches", "analysis"),
    "analyze_postings": ("Analyse Batches", "analysis"),
    "merge_and_calculate_metrics": ("Compute Metrics", "analysis"),
    "generate_structured_market_brief": ("Generate Brief", "analysis"),
    "validate_and_export": ("Validate & Export", "terminal"),
    "__end__": ("End", "terminal"),
}


class RunNotFoundError(KeyError):
    """Raised when a requested thread_id does not exist in the server registry."""


class InvalidRunStateError(RuntimeError):
    """Raised when an operation is invalid for the run's current lifecycle state."""


@dataclass
class _RunMetadata:
    thread_id: str
    created_at: datetime
    updated_at: datetime
    original_request: str
    executed_nodes: list[str] = field(default_factory=list)
    node_timings: list[NodeTimingRecord] = field(default_factory=list)
    last_snapshot: Any = None
    in_flight: bool = False
    async_error: str | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)
    exec_lock: threading.Lock = field(default_factory=threading.Lock)


class ScoutRunManager:
    """Manages compiled StateGraph execution, InMemorySaver checkpointing, and thread isolation."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        llm_factory: Callable[[], Any] | None = None,
        checkpointer: InMemorySaver | None = None,
        jobs_provider: JobsProvider | None = None,
        quota_tracker: QuotaTracker | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._quota_tracker = quota_tracker or QuotaTracker(
            budget_limit=self._settings.live_request_budget
        )
        self._graph, self._checkpointer = build_scout_graph(
            settings=self._settings,
            checkpointer=checkpointer,
            llm_factory=llm_factory,
            jobs_provider=jobs_provider,
            quota_tracker=self._quota_tracker,
        )
        self._runs: dict[str, _RunMetadata] = {}
        self._registry_lock = threading.RLock()
        self._llm_connectivity: Literal["unknown", "verified", "error"] = "unknown"
        self._adzuna_connectivity: Literal["unknown", "verified", "error"] = "unknown"

    @property
    def provider_connectivity(self) -> tuple[Literal["unknown", "verified", "error"], Literal["unknown", "verified", "error"]]:
        """Return observed connectivity states from actual graph runs (never polls external APIs)."""
        return self._llm_connectivity, self._adzuna_connectivity

    @property
    def quota_tracker(self) -> QuotaTracker:
        """Expose current live API quota tracker."""
        return self._quota_tracker

    @property
    def compiled_graph(self) -> Any:
        """Expose the compiled StateGraph for inspection and Mermaid export."""
        return self._graph

    def export_mermaid(self) -> str:
        """Return Mermaid flowchart representation from the compiled StateGraph."""
        return export_graph_mermaid(self._graph)

    def get_graph_topology(self) -> GraphTopologyResponse:
        """Extract live nodes, conditional edges, and Mermaid from the compiled StateGraph."""
        drawable = self._graph.get_graph()
        nodes: list[GraphNodeMeta] = []
        for node_id in drawable.nodes.keys():
            label, group = _NODE_DISPLAY_META.get(
                node_id,
                (node_id.replace("_", " ").title(), "analysis"),
            )
            nodes.append(GraphNodeMeta(id=node_id, label=label, stage_group=group))

        edges = [
            GraphEdgeMeta(
                source=edge.source,
                target=edge.target,
                label=str(edge.data) if edge.data else None,
                conditional=bool(edge.conditional),
            )
            for edge in drawable.edges
        ]
        return GraphTopologyResponse(
            nodes=nodes,
            edges=edges,
            mermaid=self.export_mermaid(),
        )

    def _get_metadata(self, thread_id: str) -> _RunMetadata:
        cleaned_id = thread_id.strip()
        with self._registry_lock:
            meta = self._runs.get(cleaned_id)
        if meta is None:
            raise RunNotFoundError(f"Unknown thread_id '{cleaned_id}'.")
        return meta

    def _thread_config(self, thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}}

    def _extract_pending_interrupt(self, snapshot: Any) -> PendingInterruptPayload | None:
        interrupts = getattr(snapshot, "interrupts", ()) or ()
        if not interrupts:
            return None
        raw_val = getattr(interrupts[0], "value", None)
        if not isinstance(raw_val, dict):
            return None

        interrupt_type = raw_val.get("interrupt_type")
        if interrupt_type == "clarification":
            questions = [
                q if isinstance(q, ClarificationQuestion) else ClarificationQuestion.model_validate(q)
                for q in raw_val.get("questions", [])
            ]
            return PendingInterruptPayload(
                interrupt_type="clarification",
                message=str(raw_val.get("message", "Clarification required.")),
                questions=questions,
                attempt=raw_val.get("attempt"),
                max_attempts=raw_val.get("max_attempts"),
            )
        if interrupt_type == "plan_approval":
            plan_raw = raw_val.get("search_plan")
            plan = (
                plan_raw
                if isinstance(plan_raw, SearchPlan)
                else SearchPlan.model_validate(plan_raw)
                if plan_raw is not None
                else None
            )
            return PendingInterruptPayload(
                interrupt_type="plan_approval",
                message=str(raw_val.get("message", "Search plan approval required.")),
                search_plan=plan,
            )
        return None

    def _resolve_execution_status(
        self,
        values: dict[str, Any],
        pending_interrupt: PendingInterruptPayload | None,
        *,
        in_flight: bool = False,
        async_error: str | None = None,
    ) -> ExecutionStatus:
        if async_error:
            return "failed"
        if in_flight:
            return "running"
        if pending_interrupt is not None:
            if pending_interrupt.interrupt_type == "clarification":
                return "awaiting_clarification"
            if pending_interrupt.interrupt_type == "plan_approval":
                return "awaiting_plan_approval"
        status = values.get("execution_status")
        if status in {
            "running",
            "awaiting_clarification",
            "awaiting_plan_approval",
            "completed",
            "failed",
            "cancelled",
        }:
            return status
        return "running"

    def _coerce_search_plan(self, raw_plan: Any) -> SearchPlan | None:
        if raw_plan is None:
            return None
        if isinstance(raw_plan, SearchPlan):
            return raw_plan
        if isinstance(raw_plan, BaseModel):
            return SearchPlan.model_validate(raw_plan.model_dump())
        if isinstance(raw_plan, dict):
            return SearchPlan.model_validate(raw_plan)
        return None

    def _read_snapshot_locked(
        self, meta: _RunMetadata
    ) -> tuple[Any, list[str], list[NodeTimingRecord], bool, str | None, datetime]:
        with meta.lock:
            snapshot = meta.last_snapshot
            executed = list(meta.executed_nodes)
            timings = list(meta.node_timings)
            in_flight = meta.in_flight
            async_error = meta.async_error
            updated_at = meta.updated_at
        return snapshot, executed, timings, in_flight, async_error, updated_at

    def _build_status_response(self, meta: _RunMetadata) -> RunStatusResponse:
        snapshot, executed, timings, in_flight, async_error, updated_at = self._read_snapshot_locked(meta)
        values: dict[str, Any] = getattr(snapshot, "values", {}) or {} if snapshot is not None else {}
        pending = self._extract_pending_interrupt(snapshot) if snapshot is not None else None
        status = self._resolve_execution_status(
            values,
            pending,
            in_flight=in_flight,
            async_error=async_error,
        )
        plan = self._coerce_search_plan(values.get("search_plan"))
        err = async_error or values.get("error_message")
        if err:
            err = redact_text(str(err), self._settings.secret_values())

        stage = str(values.get("pipeline_stage") or (executed[-1] if executed else "queued"))
        elapsed = round(max(0.0, (updated_at - meta.created_at).total_seconds()), 2)

        resolved_role = plan.canonical_role if plan is not None else values.get("parsed_role")
        resolved_location = plan.location if plan is not None else values.get("parsed_location")
        geographic_scope = plan.geographic_scope if plan is not None else values.get("geographic_scope")
        termination_reason = values.get("search_termination_reason")
        relevant_count = len(values.get("relevant_postings") or [])
        unanalyzed_count = int(values.get("unanalyzed_posting_count", 0))
        completed_with_limitations = (
            status == "completed"
            and (
                (termination_reason is not None and termination_reason not in {"target_reached", "minimum_threshold_met"})
                or (plan is not None and relevant_count < plan.minimum_relevant_posting_threshold)
                or unanalyzed_count > 0
                or relevant_count == 0
            )
        )

        return RunStatusResponse(
            thread_id=meta.thread_id,
            execution_status=status,
            pipeline_stage=stage,
            executed_nodes=executed,
            node_timings=timings,
            created_at=meta.created_at,
            updated_at=updated_at,
            elapsed_seconds=elapsed,
            clarification_attempts=int(values.get("clarification_attempts", 0)),
            max_clarification_attempts=int(
                values.get("max_clarification_attempts", self._settings.max_search_retries)
            ),
            has_search_plan=plan is not None,
            has_computed_metrics=values.get("computed_market_metrics") is not None,
            has_market_brief=values.get("final_market_brief") is not None,
            original_request=values.get("original_request") or meta.original_request,
            parsed_role=values.get("parsed_role"),
            parsed_location=values.get("parsed_location"),
            resolved_role=resolved_role,
            resolved_location=resolved_location,
            geographic_scope=geographic_scope,
            country=values.get("country"),
            currency=values.get("currency"),
            search_termination_reason=termination_reason,
            completed_with_limitations=completed_with_limitations,
            pending_interrupt=pending,
            assumptions=list(values.get("assumptions") or []),
            warnings=list(values.get("warnings") or []),
            error_message=err,
        )

    def _update_connectivity_from_values(self, values: dict[str, Any], status: ExecutionStatus) -> None:
        if values.get("search_plan") is not None or values.get("parsed_role"):
            if status != "failed":
                self._llm_connectivity = "verified"
        for meta_entry in values.get("tool_execution_metadata") or []:
            if isinstance(meta_entry, dict) and meta_entry.get("node") == "execute_jobs_api_tool":
                entry_status = str(meta_entry.get("status") or "")
                if entry_status == "success":
                    self._adzuna_connectivity = "verified"
                elif entry_status in {"fatal_provider_error", "provider_error"} and self._adzuna_connectivity != "verified":
                    self._adzuna_connectivity = "error"

    def _run_graph_stream(self, meta: _RunMetadata, graph_input: Any) -> None:
        config = self._thread_config(meta.thread_id)
        with meta.exec_lock:
            try:
                last_tick = time.perf_counter()
                for chunk in self._graph.stream(graph_input, config=config, stream_mode="updates"):
                    tick = time.perf_counter()
                    duration_ms = round(max(0.0, (tick - last_tick) * 1000.0), 2)
                    last_tick = tick
                    now = datetime.now(timezone.utc)
                    snapshot = self._graph.get_state(config)
                    with meta.lock:
                        for node_name in chunk.keys():
                            if node_name != "__interrupt__":
                                meta.executed_nodes.append(node_name)
                                meta.node_timings.append(
                                    NodeTimingRecord(node=node_name, duration_ms=duration_ms)
                                )
                        meta.last_snapshot = snapshot
                        meta.updated_at = now
                final_snapshot = self._graph.get_state(config)
                final_values: dict[str, Any] = getattr(final_snapshot, "values", {}) or {} if final_snapshot is not None else {}
                final_status = str(final_values.get("execution_status") or "running")
                self._update_connectivity_from_values(
                    final_values,
                    final_status,  # type: ignore[arg-type]
                )
                with meta.lock:
                    meta.last_snapshot = final_snapshot
                    meta.updated_at = datetime.now(timezone.utc)
                    meta.in_flight = False
            except Exception as exc:
                safe_err = redact_text(str(exc), self._settings.secret_values())
                logger.exception("Graph execution failed for %s: %s", meta.thread_id, safe_err)
                with meta.lock:
                    meta.async_error = safe_err
                    meta.updated_at = datetime.now(timezone.utc)
                    meta.in_flight = False

    def start_run(
        self,
        *,
        request_text: str,
        plan_approval_enabled: bool = False,
        run_overrides: dict[str, Any] | None = None,
        background: bool = False,
    ) -> RunStatusResponse:
        """Start a new graph run under a server-generated unique thread_id."""
        now = datetime.now(timezone.utc)
        thread_id = f"scout-{uuid4().hex}"
        cleaned_request = request_text.strip()
        meta = _RunMetadata(
            thread_id=thread_id,
            created_at=now,
            updated_at=now,
            original_request=cleaned_request,
            in_flight=background,
        )
        with self._registry_lock:
            self._runs[thread_id] = meta

        cleaned_overrides = {
            k: v for k, v in (run_overrides or {}).items() if v is not None and v != ""
        }
        initial_state: dict[str, Any] = {
            "original_request": cleaned_request,
            "run_overrides": cleaned_overrides,
            "plan_approval_enabled": plan_approval_enabled,
            "clarification_attempts": 0,
            "max_clarification_attempts": self._settings.max_search_retries,
            "search_retry_count": 0,
            "duplicate_count": 0,
            "execution_status": "running",
        }

        if background:
            worker = threading.Thread(
                target=self._run_graph_stream,
                args=(meta, initial_state),
                daemon=True,
                name=f"scout-run-{thread_id[:12]}",
            )
            worker.start()
            return self._build_status_response(meta)

        self._run_graph_stream(meta, initial_state)
        return self._build_status_response(meta)

    def list_runs(self) -> list[RunStatusResponse]:
        """Return session runs ordered newest first."""
        with self._registry_lock:
            metas = list(self._runs.values())
        metas.sort(key=lambda m: m.created_at, reverse=True)
        return [self._build_status_response(m) for m in metas]

    def get_status(self, thread_id: str) -> RunStatusResponse:
        """Retrieve current run status for a valid server-issued thread_id."""
        meta = self._get_metadata(thread_id)
        return self._build_status_response(meta)

    def resume_run(self, thread_id: str, payload: ResumeRunRequest) -> RunStatusResponse:
        """Resume a paused run on the exact same thread using LangGraph Command(resume=...)."""
        meta = self._get_metadata(thread_id)
        with meta.lock:
            snapshot = meta.last_snapshot
            in_flight = meta.in_flight
            async_error = meta.async_error
            values = getattr(snapshot, "values", {}) or {} if snapshot is not None else {}
            pending = self._extract_pending_interrupt(snapshot) if snapshot is not None else None
            current_status = self._resolve_execution_status(
                values,
                pending,
                in_flight=in_flight,
                async_error=async_error,
            )

            if pending is None or current_status not in {
                "awaiting_clarification",
                "awaiting_plan_approval",
            }:
                raise InvalidRunStateError(
                    f"Thread '{meta.thread_id}' is not awaiting input (status='{current_status}')."
                )

            if payload.cancel:
                resume_value: Any = {"cancel": True}
            elif pending.interrupt_type == "clarification":
                if payload.answers:
                    resume_value = {"answers": payload.answers}
                elif payload.answer_text and payload.answer_text.strip():
                    resume_value = {"answer_text": payload.answer_text.strip()}
                else:
                    raise InvalidRunStateError(
                        "Clarification resumption requires 'answers', 'answer_text', or 'cancel=true'."
                    )
            else:
                if payload.approved is None and not payload.plan_edits:
                    raise InvalidRunStateError(
                        "Plan approval resumption requires 'approved', 'plan_edits', or 'cancel=true'."
                    )
                resume_value = {
                    "approved": True if payload.approved is None else payload.approved,
                    "plan_edits": payload.plan_edits or {},
                }

            if payload.background:
                meta.in_flight = True
                meta.updated_at = datetime.now(timezone.utc)

        cmd = Command(resume=resume_value)
        if payload.background:
            worker = threading.Thread(
                target=self._run_graph_stream,
                args=(meta, cmd),
                daemon=True,
                name=f"scout-resume-{meta.thread_id[:12]}",
            )
            worker.start()
            return self._build_status_response(meta)

        self._run_graph_stream(meta, cmd)
        return self._build_status_response(meta)

    def cancel_run(self, thread_id: str) -> RunStatusResponse:
        """Gracefully cancel an active or paused run."""
        meta = self._get_metadata(thread_id)
        snapshot, _, _, in_flight, async_error, _ = self._read_snapshot_locked(meta)
        values = getattr(snapshot, "values", {}) or {} if snapshot is not None else {}
        pending = self._extract_pending_interrupt(snapshot) if snapshot is not None else None
        current_status = self._resolve_execution_status(
            values,
            pending,
            in_flight=in_flight,
            async_error=async_error,
        )

        if current_status in {"completed", "failed", "cancelled"}:
            raise InvalidRunStateError(
                f"Thread '{meta.thread_id}' is already in terminal state '{current_status}'."
            )

        if pending is not None:
            self._run_graph_stream(meta, Command(resume={"cancel": True}))
        else:
            with meta.exec_lock:
                config = self._thread_config(meta.thread_id)
                self._graph.update_state(
                    config,
                    {
                        "execution_status": "cancelled",
                        "warnings": ["Run cancelled by user."],
                    },
                )
                updated_snapshot = self._graph.get_state(config)
                with meta.lock:
                    meta.last_snapshot = updated_snapshot
                    meta.in_flight = False
                    meta.updated_at = datetime.now(timezone.utc)
        return self._build_status_response(meta)

    def get_plan(self, thread_id: str) -> SearchPlanResponse:
        """Retrieve the generated SearchPlan for a thread once available."""
        meta = self._get_metadata(thread_id)
        snapshot, _, _, in_flight, async_error, _ = self._read_snapshot_locked(meta)
        values = getattr(snapshot, "values", {}) or {} if snapshot is not None else {}
        pending = self._extract_pending_interrupt(snapshot) if snapshot is not None else None
        status = self._resolve_execution_status(
            values,
            pending,
            in_flight=in_flight,
            async_error=async_error,
        )
        plan = self._coerce_search_plan(values.get("search_plan"))
        if plan is None:
            raise InvalidRunStateError(
                f"Search plan is not available yet for thread '{meta.thread_id}' (status='{status}')."
            )
        return SearchPlanResponse(
            thread_id=meta.thread_id,
            execution_status=status,
            plan_approved=bool(values.get("plan_approved", False)),
            search_plan=plan,
        )

    def get_state(self, thread_id: str) -> SanitizedRunStateResponse:
        """Return sanitized graph state excluding secrets and raw LLM message internals."""
        meta = self._get_metadata(thread_id)
        snapshot, executed, timings, in_flight, async_error, updated_at = self._read_snapshot_locked(meta)
        values = getattr(snapshot, "values", {}) or {} if snapshot is not None else {}
        pending = self._extract_pending_interrupt(snapshot) if snapshot is not None else None
        status = self._resolve_execution_status(
            values,
            pending,
            in_flight=in_flight,
            async_error=async_error,
        )
        plan = self._coerce_search_plan(values.get("search_plan"))

        questions = [
            q if isinstance(q, ClarificationQuestion) else ClarificationQuestion.model_validate(q)
            for q in (values.get("clarification_questions") or [])
        ]
        history = [
            t if isinstance(t, ClarificationTurn) else ClarificationTurn.model_validate(t)
            for t in (values.get("clarification_history") or [])
        ]
        err = async_error or values.get("error_message")
        if err:
            err = redact_text(str(err), self._settings.secret_values())

        stage = str(values.get("pipeline_stage") or (executed[-1] if executed else "queued"))
        elapsed = round(max(0.0, (updated_at - meta.created_at).total_seconds()), 2)
        conflicts = [
            c if isinstance(c, ConflictRecord) else ConflictRecord.model_validate(c)
            for c in (values.get("detected_conflicts") or [])
        ]
        resolved_role = plan.canonical_role if plan is not None else values.get("parsed_role")
        resolved_location = plan.location if plan is not None else values.get("parsed_location")
        geographic_scope = plan.geographic_scope if plan is not None else values.get("geographic_scope")
        termination_reason = values.get("search_termination_reason")
        relevant_count = len(values.get("relevant_postings") or [])
        unanalyzed_count = int(values.get("unanalyzed_posting_count", 0))
        completed_with_limitations = (
            status == "completed"
            and (
                (termination_reason is not None and termination_reason not in {"target_reached", "minimum_threshold_met"})
                or (plan is not None and relevant_count < plan.minimum_relevant_posting_threshold)
                or unanalyzed_count > 0
                or relevant_count == 0
            )
        )

        return SanitizedRunStateResponse(
            thread_id=meta.thread_id,
            execution_status=status,
            pipeline_stage=stage,
            executed_nodes=executed,
            node_timings=timings,
            elapsed_seconds=elapsed,
            original_request=str(values.get("original_request") or meta.original_request),
            parsed_role=values.get("parsed_role"),
            parsed_location=values.get("parsed_location"),
            resolved_role=resolved_role,
            resolved_location=resolved_location,
            geographic_scope=geographic_scope,
            country=values.get("country"),
            seniority=values.get("seniority"),
            work_mode=values.get("work_mode"),
            currency=values.get("currency"),
            user_provided_fields=list(values.get("user_provided_fields") or []),
            inferred_defaults=dict(values.get("inferred_defaults") or {}),
            detected_conflicts=conflicts,
            is_request_clear=bool(values.get("is_request_clear", False)),
            validation_issues=list(values.get("validation_issues") or []),
            clarification_questions=questions,
            clarification_history=history,
            clarification_attempts=int(values.get("clarification_attempts", 0)),
            max_clarification_attempts=int(
                values.get("max_clarification_attempts", self._settings.max_search_retries)
            ),
            plan_approval_enabled=bool(values.get("plan_approval_enabled", False)),
            plan_approved=bool(values.get("plan_approved", False)),
            search_plan=plan,
            search_retry_count=int(values.get("search_retry_count", 0)),
            search_termination_reason=termination_reason,
            completed_with_limitations=completed_with_limitations,
            broadening_history=list(values.get("broadening_history") or []),
            tool_calls_used=int(values.get("tool_calls_used", 0)),
            raw_posting_count=int(
                values.get("fetched_posting_count", len(values.get("raw_postings") or []))
            ),
            unique_posting_count=int(values.get("unique_posting_count", 0)),
            relevant_posting_count=relevant_count,
            duplicate_count=int(values.get("duplicate_count", 0)),
            rejected_posting_count=int(values.get("rejected_posting_count", 0)),
            unanalyzed_posting_count=unanalyzed_count,
            rejection_reasons_summary=dict(values.get("rejection_reasons_summary") or {}),
            quota_usage=self._quota_tracker.snapshot(),
            has_computed_metrics=values.get("computed_market_metrics") is not None,
            has_market_brief=values.get("final_market_brief") is not None,
            tool_execution_metadata=list(values.get("tool_execution_metadata") or []),
            assumptions=list(values.get("assumptions") or []),
            warnings=list(values.get("warnings") or []),
            pending_interrupt=pending,
            error_message=err,
        )

    def get_metrics(self, thread_id: str) -> ComputedMetricsResponse:
        """Return computed deterministic market metrics once available."""
        meta = self._get_metadata(thread_id)
        snapshot, _, _, in_flight, async_error, _ = self._read_snapshot_locked(meta)
        values = getattr(snapshot, "values", {}) or {} if snapshot is not None else {}
        pending = self._extract_pending_interrupt(snapshot) if snapshot is not None else None
        status = self._resolve_execution_status(
            values,
            pending,
            in_flight=in_flight,
            async_error=async_error,
        )
        raw_metrics = values.get("computed_market_metrics")
        if raw_metrics is None:
            raise InvalidRunStateError(
                f"Computed market metrics are not available yet for thread '{meta.thread_id}' (status='{status}')."
            )
        metrics = ComputedMarketMetrics.model_validate(raw_metrics)
        return ComputedMetricsResponse(
            thread_id=meta.thread_id,
            execution_status=status,
            computed_market_metrics=metrics,
        )

    def get_brief(self, thread_id: str) -> MarketBriefResponse:
        """Return validated MarketBrief and rendered Markdown once available."""
        meta = self._get_metadata(thread_id)
        snapshot, _, _, in_flight, async_error, _ = self._read_snapshot_locked(meta)
        values = getattr(snapshot, "values", {}) or {} if snapshot is not None else {}
        pending = self._extract_pending_interrupt(snapshot) if snapshot is not None else None
        status = self._resolve_execution_status(
            values,
            pending,
            in_flight=in_flight,
            async_error=async_error,
        )
        raw_brief = values.get("final_market_brief")
        if raw_brief is None:
            raise InvalidRunStateError(
                f"Market brief is not available yet for thread '{meta.thread_id}' (status='{status}')."
            )
        brief = MarketBrief.model_validate(raw_brief)
        return MarketBriefResponse(
            thread_id=meta.thread_id,
            execution_status=status,
            market_brief=brief,
            markdown=render_brief_markdown(brief),
        )

    def get_evidence(self, thread_id: str) -> EvidenceRegistryResponse:
        """Return evidence registry records from the final brief or relevant postings."""
        meta = self._get_metadata(thread_id)
        snapshot, _, _, _, _, _ = self._read_snapshot_locked(meta)
        values = getattr(snapshot, "values", {}) or {} if snapshot is not None else {}
        raw_brief = values.get("final_market_brief")
        if raw_brief is not None:
            brief = MarketBrief.model_validate(raw_brief)
            records = brief.evidence_registry
        else:
            postings = [
                p if isinstance(p, JobPosting) else JobPosting.model_validate(p)
                for p in (values.get("relevant_postings") or [])
            ]
            records = build_evidence_registry(
                postings,
                extractions=values.get("batch_analysis_results") or [],
            )
        return EvidenceRegistryResponse(
            thread_id=meta.thread_id,
            total_records=len(records),
            records=records,
        )

    def export_brief(self, thread_id: str, fmt: str) -> tuple[str, str, str]:
        """Return (filename, media_type, content) for JSON or Markdown brief download."""
        brief_resp = self.get_brief(thread_id)
        status = self.get_status(thread_id)
        role_slug = re.sub(r"[^a-z0-9]+", "-", (status.resolved_role or status.parsed_role or "market").lower()).strip("-") or "market"
        loc_slug = re.sub(r"[^a-z0-9]+", "-", (status.resolved_location or status.parsed_location or "report").lower()).strip("-") or "report"
        date_slug = status.updated_at.strftime("%Y-%m-%d")
        base_name = f"talent-scout-{role_slug}-{loc_slug}-{date_slug}"

        fmt_clean = fmt.strip().lower()
        if fmt_clean == "json":
            return (
                f"{base_name}.json",
                "application/json",
                brief_resp.market_brief.model_dump_json(indent=2),
            )
        if fmt_clean in {"md", "markdown"}:
            return (
                f"{base_name}.md",
                "text/markdown; charset=utf-8",
                brief_resp.markdown,
            )
        raise ValueError(f"Unsupported export format '{fmt}'. Expected 'json' or 'markdown'.")
