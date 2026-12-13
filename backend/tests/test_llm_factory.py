"""Unit tests for the reusable Gemini LLM factory and capability checks."""

from types import SimpleNamespace

import pytest

from app.core.config import ConfigurationError, Settings
from app.core.llm import MarketProbe, create_llm, verify_llm_capabilities


def test_create_llm_requires_google_api_key() -> None:
    settings = Settings(_env_file=None, google_api_key=None)
    with pytest.raises(ConfigurationError):
        create_llm(settings=settings)


def test_create_llm_uses_configured_model() -> None:
    settings = Settings(
        _env_file=None,
        google_api_key="AIzaFakeTestKey123456789012345",
        llm_model="gemini-2.5-flash",
    )
    llm = create_llm(settings=settings)
    assert llm.model == "gemini-2.5-flash"

    override_llm = create_llm(settings=settings, model="gemini-2.5-pro")
    assert override_llm.model == "gemini-2.5-pro"


def test_verify_llm_capabilities_with_stub() -> None:
    class _FakeBoundLLM:
        def invoke(self, _prompt: str) -> SimpleNamespace:
            return SimpleNamespace(
                tool_calls=[{"name": "lookup_market_code", "args": {"country_name": "United States"}}]
            )

    class _FakeStructuredLLM:
        def invoke(self, _prompt: str) -> MarketProbe:
            return MarketProbe(
                market_code="in",
                role_focus="Senior Python Engineer",
                confidence=0.95,
            )

    class _FakeLLM:
        def bind_tools(self, _tools: list[object]) -> _FakeBoundLLM:
            return _FakeBoundLLM()

        def with_structured_output(self, _schema: type[MarketProbe]) -> _FakeStructuredLLM:
            return _FakeStructuredLLM()

    result = verify_llm_capabilities(_FakeLLM(), model_name="gemini-2.5-flash")
    assert result["tool_calling_supported"] is True
    assert result["structured_output_supported"] is True
    assert result["structured_sample"]["market_code"] == "in"
