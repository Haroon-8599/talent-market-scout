"""Minimal live end-to-end Phase 3 verification (at most 1 live Adzuna API call).

Demonstrates:
1. Natural-language intake -> validation -> SearchPlan via Google Gemini.
2. Model-driven `search_jobs` tool call via `bind_tools()`.
3. Live Adzuna API retrieval, normalization to JobPosting, deduplication, and relevance filtering.

Usage:
    backend/.venv/Scripts/python.exe scripts/verify_phase3_live.py
"""

import json
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.services.run_manager import ScoutRunManager  # noqa: E402


def main() -> int:
    base = Settings()
    configure_logging(level=base.log_level, extra_secrets=base.secret_values())

    if not base.has_google_api_key or not base.has_adzuna_credentials:
        print("BLOCKED: GOOGLE_API_KEY, ADZUNA_APP_ID, and ADZUNA_APP_KEY must be set in .env.")
        return 2

    # Strictly bound to 1 live Adzuna call to conserve the 25-call test quota.
    constrained_settings = base.model_copy(
        update={
            "per_run_tool_call_limit": 1,
            "minimum_postings": 10,
            "target_postings": 20,
            "max_search_retries": 0,
        }
    )
    manager = ScoutRunManager(settings=constrained_settings)

    status = manager.start_run(request_text="Data Analyst, Bangalore.")
    state = manager.get_state(status.thread_id)

    summary = {
        "thread_id": status.thread_id,
        "execution_status": status.execution_status,
        "parsed_role": state.parsed_role,
        "country": state.country,
        "search_plan": state.search_plan.model_dump() if state.search_plan else None,
        "tool_calls_used": state.tool_calls_used,
        "raw_posting_count": state.raw_posting_count,
        "unique_posting_count": state.unique_posting_count,
        "duplicate_count": state.duplicate_count,
        "relevant_posting_count": state.relevant_posting_count,
        "rejected_posting_count": state.rejected_posting_count,
        "rejection_reasons_summary": state.rejection_reasons_summary,
        "quota_usage": state.quota_usage,
        "tool_execution_metadata": state.tool_execution_metadata,
        "warnings": state.warnings,
    }
    print(json.dumps(summary, indent=2, default=str))
    return 0 if status.execution_status == "completed" and state.raw_posting_count > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
