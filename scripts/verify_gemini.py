"""Verify Gemini LLM factory, tool calling, and structured output support.

Usage:
    backend/.venv/Scripts/python.exe scripts/verify_gemini.py
"""

import json
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import ConfigurationError, get_settings  # noqa: E402
from app.core.llm import create_llm, verify_llm_capabilities  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402


def main() -> int:
    settings = get_settings()
    configure_logging(level=settings.log_level, extra_secrets=settings.secret_values())

    if not settings.has_google_api_key:
        print(
            "BLOCKED: GOOGLE_API_KEY is not configured. "
            "Copy .env.example to .env and set GOOGLE_API_KEY to run live Gemini verification."
        )
        return 2

    try:
        llm = create_llm(settings)
        report = verify_llm_capabilities(llm, model_name=settings.llm_model)
    except ConfigurationError as exc:
        print(f"CONFIGURATION ERROR: {exc}")
        return 2
    except Exception as exc:
        print(f"VERIFICATION FAILED: {exc}")
        return 1

    print(json.dumps(report, indent=2))
    if not (report["tool_calling_supported"] and report["structured_output_supported"]):
        print("VERIFICATION FAILED: Model did not satisfy both tool calling and structured output.")
        return 1

    print("SUCCESS: Gemini model verified for tool calling and structured output.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
