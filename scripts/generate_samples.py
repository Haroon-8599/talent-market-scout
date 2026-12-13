"""Generate the two required live submission sample runs under `samples/`.

Conserves Adzuna test quota by capping `per_run_tool_call_limit=2` and
`target_postings=40` / `minimum_postings=15` per sample (at most 4 live Adzuna
calls across both samples).

Usage:
    backend/.venv/Scripts/python.exe scripts/generate_samples.py
"""

import argparse
import json
from pathlib import Path
import sys
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
SAMPLES_DIR = ROOT_DIR / "samples"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.schemas.agent import ResumeRunRequest  # noqa: E402
from app.services.run_manager import ScoutRunManager  # noqa: E402


def _save_run_artifacts(
    *,
    manager: ScoutRunManager,
    thread_id: str,
    target_dir: Path,
    extra_notes: dict[str, Any],
) -> dict[str, Any]:
    target_dir.mkdir(parents=True, exist_ok=True)
    status = manager.get_status(thread_id)
    state = manager.get_state(thread_id)
    brief_resp = manager.get_brief(thread_id) if status.has_market_brief else None
    metrics_resp = manager.get_metrics(thread_id) if status.has_computed_metrics else None

    if brief_resp is not None:
        (target_dir / "brief.json").write_text(
            brief_resp.market_brief.model_dump_json(indent=2),
            encoding="utf-8",
        )
        (target_dir / "brief.md").write_text(
            brief_resp.markdown,
            encoding="utf-8",
        )

    plan_dump = state.search_plan.model_dump(mode="json") if state.search_plan else None
    summary_payload: dict[str, Any] = {
        "thread_id": status.thread_id,
        "execution_status": status.execution_status,
        "completed_with_limitations": status.completed_with_limitations,
        "original_request": state.original_request,
        "resolved_role": status.resolved_role,
        "resolved_location": status.resolved_location,
        "geographic_scope": status.geographic_scope,
        "country": state.country,
        "currency": state.currency,
        "clarification_attempts": state.clarification_attempts,
        "questions_asked": [
            q.model_dump(mode="json")
            for turn in state.clarification_history
            for q in turn.questions
        ],
        "answers_given": [turn.answers for turn in state.clarification_history],
        "search_parameters": plan_dump,
        "executed_queries": [
            m.get("arguments")
            for m in state.tool_execution_metadata
            if m.get("node") == "execute_jobs_api_tool"
        ],
        "evidence_counts": {
            "provider_reported_total": (
                metrics_resp.computed_market_metrics.demand.provider_reported_total
                if metrics_resp
                else None
            ),
            "raw_fetched_postings": state.raw_posting_count,
            "duplicates_removed": state.duplicate_count,
            "unique_postings": state.unique_posting_count,
            "irrelevant_removed": state.rejected_posting_count,
            "relevant_postings": state.relevant_posting_count,
            "analyzed_postings": (
                metrics_resp.computed_market_metrics.analysis_coverage.analyzed_posting_count
                if metrics_resp
                else 0
            ),
            "disclosed_salary_count": (
                metrics_resp.computed_market_metrics.compensation.disclosed_salary_count
                if metrics_resp
                else 0
            ),
            "valid_salary_sample_count": (
                metrics_resp.computed_market_metrics.compensation.valid_salary_sample_count
                if metrics_resp
                else 0
            ),
        },
        "search_retries": state.search_retry_count,
        "search_termination_reason": state.search_termination_reason,
        "assumptions": state.assumptions,
        "limitations": (
            brief_resp.market_brief.run_notes.data_limitations
            if brief_resp is not None
            else state.warnings
        ),
        "warnings": state.warnings,
        "quota_usage": state.quota_usage,
        **extra_notes,
    }
    (target_dir / "run_summary.json").write_text(
        json.dumps(summary_payload, indent=2),
        encoding="utf-8",
    )
    return summary_payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate submission sample runs.")
    parser.add_argument(
        "--only",
        choices=["all", "1", "2"],
        default="all",
        help="Run both samples or only sample 1 / sample 2.",
    )
    args = parser.parse_args()

    base = Settings()
    configure_logging(level=base.log_level, extra_secrets=base.secret_values())

    if not base.has_google_api_key or not base.has_adzuna_credentials:
        print("BLOCKED: Missing GOOGLE_API_KEY, ADZUNA_APP_ID, or ADZUNA_APP_KEY in .env.")
        return 2

    bounded = base.model_copy(
        update={
            "per_run_tool_call_limit": 2,
            "target_postings": 40,
            "minimum_postings": 15,
            "max_search_retries": 2,
            "batch_size": 30,
        }
    )
    manager = ScoutRunManager(settings=bounded)

    if args.only in {"all", "1"}:
        # Sample 1: Clear request -> skips clarification
        s1_status = manager.start_run(request_text="Data Analyst, Bangalore.")
        s1_summary = _save_run_artifacts(
            manager=manager,
            thread_id=s1_status.thread_id,
            target_dir=SAMPLES_DIR / "sample_1_data_analyst_bangalore",
            extra_notes={
                "expected_behavior": "Clear hiring request skips clarification interrupt cleanly.",
            },
        )
        print(f"Sample 1 status={s1_summary['execution_status']} relevant={s1_summary['evidence_counts']['relevant_postings']}")

    if args.only in {"all", "2"}:
        # Sample 2: Ambiguous request -> interrupt() -> same-thread resume
        s2_initial = manager.start_run(request_text="Engineer, Texas.")
        if s2_initial.execution_status != "awaiting_clarification" or s2_initial.pending_interrupt is None:
            print(f"Sample 2 unexpected initial status: {s2_initial.execution_status}")
            return 1

        answers_payload: dict[str, str] = {}
        for q in s2_initial.pending_interrupt.questions:
            if q.id == "role_specialization":
                answers_payload[q.id] = "Software Engineer"
            elif q.id == "seniority":
                answers_payload[q.id] = "Mid-level"
            elif q.id == "market_location":
                answers_payload[q.id] = "Texas, United States"

        s2_resumed = manager.resume_run(
            s2_initial.thread_id,
            ResumeRunRequest(answers=answers_payload),
        )
        if s2_resumed.execution_status == "awaiting_clarification" and s2_resumed.pending_interrupt:
            followup = {q.id: "Software Engineer" for q in s2_resumed.pending_interrupt.questions}
            s2_resumed = manager.resume_run(
                s2_initial.thread_id,
                ResumeRunRequest(answers=followup),
            )

        s2_summary = _save_run_artifacts(
            manager=manager,
            thread_id=s2_resumed.thread_id,
            target_dir=SAMPLES_DIR / "sample_2_engineer_texas",
            extra_notes={
                "expected_behavior": "Ambiguous request triggers LangGraph interrupt(), pauses, and resumes on the same thread_id.",
                "initial_interrupt_thread_id": s2_initial.thread_id,
                "resumed_thread_id": s2_resumed.thread_id,
                "same_thread_preserved": s2_initial.thread_id == s2_resumed.thread_id,
            },
        )
        print(f"Sample 2 status={s2_summary['execution_status']} same_thread={s2_summary['same_thread_preserved']} relevant={s2_summary['evidence_counts']['relevant_postings']}")
        print(f"Quota usage after sample 2: {s2_summary['quota_usage']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
