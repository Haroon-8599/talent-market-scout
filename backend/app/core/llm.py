"""Reusable Google Gemini LLM factory and capability verification helpers."""

import logging
from typing import Any

from langchain_core.tools import tool
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field

from app.core.config import ConfigurationError, Settings, get_settings
from app.core.logging import redact_text

logger = logging.getLogger(__name__)


class MarketProbe(BaseModel):
    """Structured output verification schema."""

    market_code: str = Field(description="Two-letter market code such as us or in.")
    role_focus: str = Field(description="Normalized target job role.")
    confidence: float = Field(ge=0.0, le=1.0, description="Confidence score between 0 and 1.")


@tool
def lookup_market_code(country_name: str) -> str:
    """Resolve a country name to an Adzuna market code ('us' or 'in')."""
    normalized = country_name.strip().lower()
    if "india" in normalized:
        return "in"
    if "united states" in normalized or normalized in {"us", "usa"}:
        return "us"
    return "unknown"


def create_llm(
    settings: Settings | None = None,
    *,
    model: str | None = None,
    temperature: float = 0.0,
    max_retries: int | None = None,
    timeout: float | None = None,
) -> ChatGoogleGenerativeAI:
    """Create a configured ChatGoogleGenerativeAI instance from settings."""
    resolved_settings = settings or get_settings()
    if not resolved_settings.has_google_api_key:
        raise ConfigurationError(
            "GOOGLE_API_KEY is missing. Set GOOGLE_API_KEY in .env or environment variables."
        )

    resolved_model = (model or resolved_settings.llm_model).strip()
    resolved_retries = (
        resolved_settings.max_llm_retries if max_retries is None else max_retries
    )
    resolved_timeout = (
        float(resolved_settings.api_timeout_seconds) if timeout is None else timeout
    )

    logger.info(
        "Initializing Gemini LLM client (model=%s, temperature=%s, max_retries=%s)",
        resolved_model,
        temperature,
        resolved_retries,
    )

    return ChatGoogleGenerativeAI(
        model=resolved_model,
        google_api_key=resolved_settings.google_api_key.get_secret_value(),  # type: ignore[union-attr]
        temperature=temperature,
        max_retries=resolved_retries,
        timeout=resolved_timeout,
    )


def verify_llm_capabilities(llm: Any, *, model_name: str) -> dict[str, Any]:
    """Verify that the LLM instance supports LangChain tool calling and structured output."""
    try:
        tool_llm = llm.bind_tools([lookup_market_code])
        tool_response = tool_llm.invoke(
            "Use the lookup_market_code tool to resolve the market code for United States."
        )
        tool_calls = getattr(tool_response, "tool_calls", None) or []
        tool_calling_ok = any(
            isinstance(call, dict) and call.get("name") == "lookup_market_code"
            for call in tool_calls
        )

        structured_llm = llm.with_structured_output(MarketProbe)
        structured_result = structured_llm.invoke(
            "Extract the target market code ('us' or 'in') and normalized role for: "
            "'Senior Python Engineer in Bengaluru, India'."
        )
        structured_ok = isinstance(structured_result, MarketProbe)
        if not structured_ok and isinstance(structured_result, dict):
            structured_result = MarketProbe.model_validate(structured_result)
            structured_ok = True

        return {
            "model": model_name,
            "tool_calling_supported": tool_calling_ok,
            "tool_calls_observed": len(tool_calls),
            "structured_output_supported": structured_ok,
            "structured_sample": (
                structured_result.model_dump() if isinstance(structured_result, BaseModel) else None
            ),
        }
    except Exception as exc:
        settings = get_settings()
        safe_message = redact_text(str(exc), settings.secret_values())
        raise RuntimeError(f"Gemini capability verification failed: {safe_message}") from exc
