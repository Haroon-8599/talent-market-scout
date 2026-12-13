"""Live Phase 2 LangGraph HITL verification using Google Gemini (zero Adzuna API calls).

Demonstrates:
1. Clear request -> direct search plan generation.
2. Ambiguous request -> LangGraph interrupt() -> same-thread Command(resume=...) -> updated validation -> SearchPlan.

Usage:
    backend/.venv/Scripts/python.exe scripts/verify_phase2_graph.py
"""

import json
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.schemas.agent import ResumeRunRequest  # noqa: E402
from app.services.run_manager import ScoutRunManager  # noqa: E402


def main() -> int:
    settings = get_settings()
    configure_logging(level=settings.log_level, extra_secrets=settings.secret_values())

    if not settings.has_google_api_key:
        print("BLOCKED: GOOGLE_API_KEY is not configured in .env.")
        return 2

    manager = ScoutRunManager(settings=settings)

    # 1. Clear request -> skips clarification -> SearchPlan
    clear_status = manager.start_run(request_text="Data Analyst, Bangalore.")
    clear_state = manager.get_state(clear_status.thread_id)
    clear_plan = manager.get_plan(clear_status.thread_id) if clear_status.has_search_plan else None

    # 2. Ambiguous request -> interrupt() -> same-thread resume -> SearchPlan
    ambiguous_status = manager.start_run(request_text="Engineer, Texas.")
    resumed_status = None
    ambiguous_state = None
    ambiguous_plan = None

    if ambiguous_status.execution_status == "awaiting_clarification":
        resumed_status = manager.resume_run(
            ambiguous_status.thread_id,
            ResumeRunRequest(answers={"role_specialization": "Senior Backend Python Engineer"}),
        )
        ambiguous_state = manager.get_state(ambiguous_status.thread_id)
        if resumed_status.has_search_plan:
            ambiguous_plan = manager.get_plan(ambiguous_status.thread_id)

    summary = {
        "clear_flow": {
            "thread_id": clear_status.thread_id,
            "execution_status": clear_status.execution_status,
            "clarification_attempts": clear_status.clarification_attempts,
            "parsed_role": clear_state.parsed_role,
            "country": clear_state.country,
            "currency": clear_state.currency,
            "search_plan": clear_plan.search_plan.model_dump() if clear_plan else None,
        },
        "ambiguous_hitl_flow": {
            "initial_thread_id": ambiguous_status.thread_id,
            "initial_status": ambiguous_status.execution_status,
            "questions_asked": (
                [q.model_dump() for q in ambiguous_status.pending_interrupt.questions]
                if ambiguous_status.pending_interrupt
                else []
            ),
            "resumed_thread_id": resumed_status.thread_id if resumed_status else None,
            "resumed_status": resumed_status.execution_status if resumed_status else None,
            "clarification_attempts": resumed_status.clarification_attempts if resumed_status else None,
            "parsed_role_after_resume": ambiguous_state.parsed_role if ambiguous_state else None,
            "seniority_after_resume": ambiguous_state.seniority if ambiguous_state else None,
            "search_plan": ambiguous_plan.search_plan.model_dump() if ambiguous_plan else None,
        },
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
