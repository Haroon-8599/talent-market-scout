"""Deterministic LangGraph workflow tests using controlled structured LLM fixtures."""

from typing import Any

from langchain_core.messages import AIMessage
import pytest
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.schemas.agent import (
    ClarificationMergeOutput,
    HiringRequest,
    ResumeRunRequest,
    SearchPlan,
    SearchPlanDraft,
)
from app.services.run_manager import (
    InvalidRunStateError,
    RunNotFoundError,
    ScoutRunManager,
)


class _ControlledStructuredLLM:
    """Deterministic test double implementing `.with_structured_output(schema).invoke(...)`."""

    def __init__(self, schema: type[BaseModel]) -> None:
        self._schema = schema

    def _extract_prompt_text(self, messages: Any) -> str:
        if isinstance(messages, list) and messages:
            last = messages[-1]
            if isinstance(last, dict):
                return str(last.get("content", ""))
        return str(messages)

    def invoke(self, messages: Any) -> BaseModel:
        text = self._extract_prompt_text(messages)
        lower = text.lower()

        if self._schema is HiringRequest:
            if "data analyst" in lower and "bangalore" in lower:
                return HiringRequest(
                    role="Data Analyst",
                    location="Bangalore",
                    country="in",
                    currency="INR",
                    user_provided_fields=["role", "location"],
                    inferred_defaults={"country": "in", "currency": "INR"},
                )
            if "senior backend developer" in lower and "mumbai" in lower:
                return HiringRequest(
                    role="Backend Developer",
                    location="Mumbai",
                    country="in",
                    seniority="senior",
                    currency="INR",
                    user_provided_fields=["role", "location", "seniority"],
                    inferred_defaults={"country": "in", "currency": "INR"},
                )
            if "remote devops engineer" in lower and "united states" in lower:
                return HiringRequest(
                    role="DevOps Engineer",
                    location="United States",
                    country="us",
                    work_mode="remote",
                    currency="USD",
                    user_provided_fields=["role", "location", "country", "work_mode"],
                    inferred_defaults={"currency": "USD"},
                )
            if "engineer" in lower and "texas" in lower:
                return HiringRequest(
                    role="Engineer",
                    location="Texas",
                    country="us",
                    currency="USD",
                    user_provided_fields=["role", "location"],
                    inferred_defaults={"country": "us", "currency": "USD"},
                )
            return HiringRequest(
                role="Engineer",
                location=None,
                country=None,
                user_provided_fields=["role"],
            )

        if self._schema is ClarificationMergeOutput:
            if "senior backend python engineer" in lower:
                return ClarificationMergeOutput(
                    role="Backend Python Engineer",
                    seniority="senior",
                    user_provided_fields=["role", "seniority"],
                )
            if "any tech role" in lower or "not sure" in lower:
                return ClarificationMergeOutput(
                    role=None,
                    user_provided_fields=[],
                )
            return ClarificationMergeOutput(
                role="Software Engineer",
                user_provided_fields=["role"],
            )

        if self._schema is SearchPlanDraft:
            return SearchPlanDraft(
                canonical_role="Data Analyst" if "data analyst" in lower else "Backend Python Engineer",
                relevant_title_variants=[
                    "Data Analyst" if "data analyst" in lower else "Backend Python Engineer",
                    "Business Data Analyst" if "data analyst" in lower else "Python Backend Developer",
                    "Analytics Specialist" if "data analyst" in lower else "Senior Python Engineer",
                ],
                search_assumptions=[
                    "Query targets live postings within the configured Adzuna market."
                ],
            )

        raise AssertionError(f"Unexpected schema requested in fake LLM: {self._schema}")


class _ControlledToolBoundLLM:
    def invoke(self, _messages: Any) -> AIMessage:
        return AIMessage(content="Phase 2 fixture skips live tool invocation.", tool_calls=[])


class _ControlledLLM:
    def with_structured_output(self, schema: type[BaseModel]) -> _ControlledStructuredLLM:
        return _ControlledStructuredLLM(schema)

    def bind_tools(self, _tools: list[Any]) -> _ControlledToolBoundLLM:
        return _ControlledToolBoundLLM()


def _make_manager(max_retries: int = 2) -> ScoutRunManager:
    settings = Settings(
        _env_file=None,
        target_postings=100,
        minimum_postings=30,
        search_date_range_days=30,
        max_search_retries=max_retries,
    )
    return ScoutRunManager(settings=settings, llm_factory=_ControlledLLM)


@pytest.mark.parametrize(
    ("request_text", "expected_country", "expected_currency", "expected_seniority", "expected_work_mode"),
    [
        ("Data Analyst, Bangalore.", "in", "INR", None, None),
        ("Senior Backend Developer in Mumbai.", "in", "INR", "senior", None),
        ("Remote DevOps Engineer in the United States.", "us", "USD", None, "remote"),
    ],
)
def test_clear_requests_skip_clarification_and_generate_plan(
    request_text: str,
    expected_country: str,
    expected_currency: str,
    expected_seniority: str | None,
    expected_work_mode: str | None,
) -> None:
    manager = _make_manager()
    status = manager.start_run(request_text=request_text)

    assert status.execution_status == "completed"
    assert status.clarification_attempts == 0
    assert status.pending_interrupt is None
    assert status.has_search_plan is True

    state = manager.get_state(status.thread_id)
    assert state.is_request_clear is True
    assert state.country == expected_country
    assert state.currency == expected_currency
    assert state.seniority == expected_seniority
    assert state.work_mode == expected_work_mode
    assert state.clarification_history == []
    assert state.raw_posting_count == 0
    assert state.relevant_posting_count == 0

    plan_resp = manager.get_plan(status.thread_id)
    assert plan_resp.plan_approved is True
    assert plan_resp.search_plan.target_posting_count == 100
    assert plan_resp.search_plan.minimum_relevant_posting_threshold == 30
    assert plan_resp.search_plan.date_range_days == 30
    assert plan_resp.search_plan.max_search_retries == 2
    assert plan_resp.search_plan.country == expected_country
    assert plan_resp.search_plan.currency == expected_currency


def test_ambiguous_request_interrupts_and_resumes_same_thread() -> None:
    manager = _make_manager()
    initial = manager.start_run(request_text="Engineer, Texas.")

    assert initial.execution_status == "awaiting_clarification"
    assert initial.has_search_plan is False
    assert initial.pending_interrupt is not None
    assert initial.pending_interrupt.interrupt_type == "clarification"
    assert 1 <= len(initial.pending_interrupt.questions) <= 3
    assert initial.pending_interrupt.questions[0].id == "role_specialization"

    resumed = manager.resume_run(
        initial.thread_id,
        ResumeRunRequest(answers={"role_specialization": "Senior Backend Python Engineer"}),
    )

    assert resumed.thread_id == initial.thread_id
    assert resumed.execution_status == "completed"
    assert resumed.clarification_attempts == 1
    assert resumed.has_search_plan is True
    assert resumed.pending_interrupt is None

    state = manager.get_state(initial.thread_id)
    assert state.parsed_role == "Backend Python Engineer"
    assert state.seniority == "senior"
    assert state.country == "us"
    assert state.parsed_location == "Texas"
    assert len(state.clarification_history) == 1
    assert state.clarification_history[0].attempt == 1
    assert "role" in state.user_provided_fields


def test_vague_answers_trigger_bounded_clarification() -> None:
    manager = _make_manager(max_retries=2)
    run = manager.start_run(request_text="Engineer, Texas.")
    assert run.execution_status == "awaiting_clarification"

    # Attempt 1 with vague answer -> pauses again
    after_first = manager.resume_run(
        run.thread_id,
        ResumeRunRequest(answer_text="any tech role"),
    )
    assert after_first.execution_status == "awaiting_clarification"
    assert after_first.clarification_attempts == 1
    assert after_first.pending_interrupt is not None

    # Attempt 2 still vague -> bounded cap reached, proceeds cleanly with warnings
    after_second = manager.resume_run(
        run.thread_id,
        ResumeRunRequest(answer_text="not sure"),
    )
    assert after_second.execution_status == "completed"
    assert after_second.clarification_attempts == 2
    assert after_second.has_search_plan is True
    assert any("Maximum clarification attempts" in w for w in after_second.warnings)


def test_optional_plan_approval_interrupt_and_edits() -> None:
    manager = _make_manager()
    run = manager.start_run(request_text="Data Analyst, Bangalore.", plan_approval_enabled=True)

    assert run.execution_status == "awaiting_plan_approval"
    assert run.pending_interrupt is not None
    assert run.pending_interrupt.interrupt_type == "plan_approval"
    assert run.pending_interrupt.search_plan is not None
    assert run.pending_interrupt.search_plan.target_posting_count == 100

    resumed = manager.resume_run(
        run.thread_id,
        ResumeRunRequest(
            approved=True,
            plan_edits={
                "target_posting_count": 60,
                "minimum_relevant_posting_threshold": 20,
                "relevant_title_variants": ["Data Analyst", "BI Analyst"],
            },
        ),
    )

    assert resumed.execution_status == "completed"
    plan_resp = manager.get_plan(run.thread_id)
    assert plan_resp.plan_approved is True
    assert plan_resp.search_plan.target_posting_count == 60
    assert plan_resp.search_plan.minimum_relevant_posting_threshold == 20
    assert plan_resp.search_plan.relevant_title_variants == ["Data Analyst", "BI Analyst"]


def test_independent_runs_maintain_separate_state() -> None:
    manager = _make_manager()
    ambiguous = manager.start_run(request_text="Engineer, Texas.")
    clear = manager.start_run(request_text="Data Analyst, Bangalore.")

    assert ambiguous.thread_id != clear.thread_id
    assert ambiguous.execution_status == "awaiting_clarification"
    assert clear.execution_status == "completed"

    ambiguous_state = manager.get_state(ambiguous.thread_id)
    clear_state = manager.get_state(clear.thread_id)
    assert ambiguous_state.country == "us"
    assert clear_state.country == "in"
    assert clear_state.parsed_role == "Data Analyst"
    assert ambiguous_state.search_plan is None
    assert clear_state.search_plan is not None


def test_search_plan_pydantic_validation() -> None:
    plan = SearchPlan(
        canonical_role="Data Analyst",
        relevant_title_variants=["Data Analyst", "Data Analyst", "BI Analyst"],
        location="Bangalore",
        country="in",
        currency="INR",
    )
    assert plan.relevant_title_variants == ["Data Analyst", "BI Analyst"]

    with pytest.raises(ValidationError):
        SearchPlan(
            canonical_role="Data Analyst",
            relevant_title_variants=["Data Analyst"],
            location="Bangalore",
            country="in",
            currency="INR",
            target_posting_count=20,
            minimum_relevant_posting_threshold=30,
        )


def test_invalid_thread_and_cancellation_handling() -> None:
    manager = _make_manager()
    with pytest.raises(RunNotFoundError):
        manager.get_status("scout-nonexistent")

    paused = manager.start_run(request_text="Engineer, Texas.")
    cancelled = manager.cancel_run(paused.thread_id)
    assert cancelled.execution_status == "cancelled"

    with pytest.raises(InvalidRunStateError):
        manager.resume_run(
            paused.thread_id,
            ResumeRunRequest(answer_text="Backend Engineer"),
        )
