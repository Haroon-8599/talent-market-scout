"""Health check response schema."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


ProviderConnectivityStatus = Literal["unknown", "verified", "error"]


class HealthResponse(BaseModel):
    """Service readiness and configuration status returned by `/api/health`."""

    status: Literal["ok"] = "ok"
    app_name: str
    version: str
    environment: str
    llm_model: str
    llm_configured: bool
    adzuna_configured: bool
    llm_connectivity: ProviderConnectivityStatus = "unknown"
    adzuna_connectivity: ProviderConnectivityStatus = "unknown"
    supported_markets: list[str] = Field(default_factory=lambda: ["us", "in"])
    timestamp: datetime
