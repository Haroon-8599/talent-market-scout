"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_LLM_MODEL = "gemini-2.5-flash"
DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]


class ConfigurationError(RuntimeError):
    """Raised when required application configuration is missing or invalid."""


class Settings(BaseSettings):
    """Strongly typed runtime settings sourced from environment and `.env` files."""

    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application metadata
    app_name: str = "Talent Market Scout"
    app_version: str = "0.1.0"
    environment: str = "development"
    log_level: str = "INFO"

    # CORS configuration (explicit origins only)
    cors_origins: list[str] = DEFAULT_CORS_ORIGINS

    # LLM configuration
    google_api_key: SecretStr | None = None
    llm_model: str = DEFAULT_LLM_MODEL

    # Adzuna API configuration
    adzuna_app_id: SecretStr | None = None
    adzuna_app_key: SecretStr | None = None
    adzuna_base_url: str = "https://api.adzuna.com/v1/api/jobs"
    jobs_provider: str = "adzuna"

    # Pipeline, quota protection & retry parameters
    target_postings: int = 100
    minimum_postings: int = 30
    max_search_retries: int = 2
    search_date_range_days: int = 30
    max_expanded_date_range_days: int = 90
    batch_size: int = 30
    max_batch_estimated_tokens: int = 16000
    api_timeout_seconds: int = 30
    max_api_retries: int = 2
    max_llm_retries: int = 2
    live_request_budget: int = 25
    per_run_tool_call_limit: int = 6
    max_pages_per_query: int = 2
    results_per_page_limit: int = 50

    @field_validator("llm_model", mode="before")
    @classmethod
    def _default_blank_llm_model(cls, value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return DEFAULT_LLM_MODEL
        return str(value).strip()

    @field_validator("google_api_key", "adzuna_app_id", "adzuna_app_key", mode="before")
    @classmethod
    def _empty_secret_to_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: Any) -> list[str]:
        if isinstance(value, str):
            origins = [item.strip() for item in value.split(",") if item.strip()]
            return origins or DEFAULT_CORS_ORIGINS
        return value

    @property
    def has_google_api_key(self) -> bool:
        return self.google_api_key is not None and bool(
            self.google_api_key.get_secret_value().strip()
        )

    @property
    def has_adzuna_credentials(self) -> bool:
        return (
            self.adzuna_app_id is not None
            and bool(self.adzuna_app_id.get_secret_value().strip())
            and self.adzuna_app_key is not None
            and bool(self.adzuna_app_key.get_secret_value().strip())
        )

    def secret_values(self) -> list[str]:
        """Return configured secret strings for log redaction."""
        secrets: list[str] = []
        for secret in (self.google_api_key, self.adzuna_app_id, self.adzuna_app_key):
            if secret is not None:
                raw = secret.get_secret_value().strip()
                if raw:
                    secrets.append(raw)
        return secrets

    def redacted_summary(self) -> dict[str, Any]:
        """Return a safe summary of settings with all secrets masked."""
        return {
            "app_name": self.app_name,
            "app_version": self.app_version,
            "environment": self.environment,
            "llm_model": self.llm_model,
            "google_api_key_configured": self.has_google_api_key,
            "adzuna_credentials_configured": self.has_adzuna_credentials,
            "target_postings": self.target_postings,
            "minimum_postings": self.minimum_postings,
            "api_timeout_seconds": self.api_timeout_seconds,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
