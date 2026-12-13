"""FastAPI application entry point for Talent Market Scout."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
import logging
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.health import router as health_router
from app.api.runs import router as runs_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.services.jobs_provider import JobsProvider
from app.services.run_manager import ScoutRunManager

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    llm_factory: Callable[[], Any] | None = None,
    jobs_provider: JobsProvider | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    configure_logging(
        level=resolved_settings.log_level,
        extra_secrets=resolved_settings.secret_values(),
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "Starting %s v%s (env=%s, config=%s)",
            resolved_settings.app_name,
            resolved_settings.app_version,
            resolved_settings.environment,
            resolved_settings.redacted_summary(),
        )
        yield
        logger.info("Shutting down %s", resolved_settings.app_name)

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        description="Evidence-backed talent market intelligence backend.",
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings
    application.state.run_manager = ScoutRunManager(
        settings=resolved_settings,
        llm_factory=llm_factory,
        jobs_provider=jobs_provider,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
    )

    application.include_router(health_router, prefix="/api")
    application.include_router(runs_router, prefix="/api")
    return application


app = create_app()
