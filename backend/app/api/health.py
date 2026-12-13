"""Health and service readiness endpoint."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request

from app.core.config import Settings, get_settings
from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


def _resolve_settings(request: Request) -> Settings:
    app_settings = getattr(request.app.state, "settings", None)
    return app_settings if isinstance(app_settings, Settings) else get_settings()


@router.get("/health", response_model=HealthResponse, summary="Service health check")
def get_health(
    request: Request,
    settings: Settings = Depends(_resolve_settings),
) -> HealthResponse:
    """Return service status and non-sensitive configuration/connectivity flags."""
    run_manager = getattr(request.app.state, "run_manager", None)
    llm_conn = "unknown"
    adzuna_conn = "unknown"
    if run_manager is not None and hasattr(run_manager, "provider_connectivity"):
        llm_conn, adzuna_conn = run_manager.provider_connectivity

    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        llm_model=settings.llm_model,
        llm_configured=settings.has_google_api_key,
        adzuna_configured=settings.has_adzuna_credentials,
        llm_connectivity=llm_conn,
        adzuna_connectivity=adzuna_conn,
        supported_markets=["us", "in"],
        timestamp=datetime.now(timezone.utc),
    )
