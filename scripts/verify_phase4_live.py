"""Minimal live end-to-end Phase 4 verification (at most 1 live Adzuna API call).

Demonstrates the complete pipeline from natural-language request -> SearchPlan ->
live Adzuna search_jobs tool call -> deduplication/filtering -> batch LLM skill
extraction -> deterministic NumPy metrics -> validated MarketBrief + Markdown.

Usage:
    backend/.venv/Scripts/python.exe scripts/verify_phase4_live.py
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

    # Strictly bound to 1 live Adzuna request to conserve the 25-call test quota.
    constrained_settings = base.model_copy(
        update={
            "per_run_tool_call_limit": 1,
            "minimum_postings": 10,
            "target_postings": 30,
            "max_search_retries": 0,
            "batch_size": 30,
        }
    )
    manager = ScoutRunManager(settings=constrained_settings)

    status = manager.start_run(request_text="Data Analyst, Bangalore.")
    state = manager.get_state(status.thread_id)
    metrics_resp = manager.get_metrics(status.thread_id) if status.has_computed_metrics else None
    brief_resp = manager.get_brief(status.thread_id) if status.has_market_brief else None

    output = {
        "thread_id": status.thread_id,
        "execution_status": status.execution_status,
        "quota_usage": state.quota_usage,
        "demand": metrics_resp.computed_market_metrics.demand.model_dump(mode="json") if metrics_resp else None,
        "compensation": metrics_resp.computed_market_metrics.compensation.model_dump(mode="json") if metrics_resp else None,
        "top_skills": [
            s.model_dump(mode="json")
            for s in (metrics_resp.computed_market_metrics.skills.top_skills[:8] if metrics_resp else [])
        ],
        "hiring_outlook": metrics_resp.computed_market_metrics.hiring_outlook.model_dump(mode="json") if metrics_resp else None,
        "confidence": metrics_resp.computed_market_metrics.confidence.model_dump(mode="json") if metrics_resp else None,
        "brief_summary": brief_resp.market_brief.summary if brief_resp else None,
        "brief_insights": [
            i.model_dump(mode="json") for i in (brief_resp.market_brief.insights if brief_resp else [])
        ],
        "recommendations": brief_resp.market_brief.recommendations.model_dump(mode="json") if brief_resp else None,
        "evidence_count": len(brief_resp.market_brief.evidence_registry) if brief_resp else 0,
        "markdown_preview": brief_resp.markdown[:700] if brief_resp else None,
        "warnings": status.warnings,
    }
    print(json.dumps(output, indent=2, default=str))
    return 0 if status.execution_status == "completed" and brief_resp is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
