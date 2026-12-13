"""Tests for environment configuration and secret-redacting logging."""

import logging

from app.core.config import DEFAULT_LLM_MODEL, Settings
from app.core.logging import REDACTED_PLACEHOLDER, SecretRedactingFilter, redact_text


def test_blank_llm_model_uses_default() -> None:
    settings = Settings(_env_file=None, llm_model="   ", google_api_key="")
    assert settings.llm_model == DEFAULT_LLM_MODEL
    assert settings.has_google_api_key is False
    assert settings.has_adzuna_credentials is False


def test_custom_llm_model_and_redacted_summary() -> None:
    settings = Settings(
        _env_file=None,
        llm_model="gemini-2.5-pro",
        google_api_key="AIzaFakeTestKey123456789012345",
        adzuna_app_id="demo_app_id_123",
        adzuna_app_key="demo_app_key_secret",
    )
    assert settings.llm_model == "gemini-2.5-pro"
    assert settings.has_google_api_key is True
    assert settings.has_adzuna_credentials is True

    summary_text = str(settings.redacted_summary())
    assert "AIzaFakeTestKey" not in summary_text
    assert "demo_app_id_123" not in summary_text
    assert "demo_app_key_secret" not in summary_text


def test_secret_redaction_scrubs_query_params_and_tokens() -> None:
    raw = (
        "GET https://api.adzuna.com/v1/api/jobs/us/search/1"
        "?app_id=myid1234&app_key=supersecretkey99&what=python "
        "token=AIzaFakeGoogleKeyValue1234567890"
    )
    scrubbed = redact_text(raw, extra_secrets=("myid1234", "supersecretkey99"))
    assert "myid1234" not in scrubbed
    assert "supersecretkey99" not in scrubbed
    assert "AIzaFakeGoogleKeyValue" not in scrubbed
    assert REDACTED_PLACEHOLDER in scrubbed


def test_logging_filter_redacts_formatted_record() -> None:
    log_filter = SecretRedactingFilter(extra_secrets=("secret_adzuna_key",))
    record = logging.LogRecord(
        name="test.logger",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Failed request with key=%s",
        args=("secret_adzuna_key",),
        exc_info=None,
    )
    assert log_filter.filter(record) is True
    assert "secret_adzuna_key" not in record.getMessage()
    assert REDACTED_PLACEHOLDER in record.getMessage()
