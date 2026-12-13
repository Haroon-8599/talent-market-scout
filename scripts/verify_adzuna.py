"""Verify live Adzuna API connectivity for US and India markets.

Quota guardrail: executes at most 2 live API calls (1 for 'us', 1 for 'in').

Usage:
    backend/.venv/Scripts/python.exe scripts/verify_adzuna.py
"""

import asyncio
import json
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import ConfigurationError, get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.services.adzuna_client import AdzunaClient, summarize_salary_metadata  # noqa: E402

_MARKET_PROBES: tuple[tuple[str, str], ...] = (
    ("us", "software engineer"),
    ("in", "software engineer"),
)


async def _run_checks() -> int:
    settings = get_settings()
    configure_logging(level=settings.log_level, extra_secrets=settings.secret_values())

    if not settings.has_adzuna_credentials:
        print(
            "BLOCKED: ADZUNA_APP_ID / ADZUNA_APP_KEY are not configured. "
            "Copy .env.example to .env and set Adzuna credentials to run live connectivity checks."
        )
        return 2

    client = AdzunaClient(settings=settings)
    summaries = []

    for market, query in _MARKET_PROBES:
        try:
            response = await client.search_jobs(
                country=market,
                what=query,
                page=1,
                results_per_page=10,
                max_days_old=settings.search_date_range_days,
            )
            summary = summarize_salary_metadata(response, market=market)
            summaries.append(summary.model_dump())
        except ConfigurationError as exc:
            print(f"CONFIGURATION ERROR: {exc}")
            return 2
        except Exception as exc:
            print(f"VERIFICATION FAILED for market '{market}': {exc}")
            return 1

    print(json.dumps({"markets_verified": summaries}, indent=2))
    print("SUCCESS: Adzuna API connectivity verified for 'us' and 'in' (2 live requests used).")
    return 0


def main() -> int:
    return asyncio.run(_run_checks())


if __name__ == "__main__":
    raise SystemExit(main())
