"""Tests for FastAPI health endpoint and explicit CORS policy."""

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_health_endpoint_reports_readiness_without_leaking_secrets() -> None:
    settings = Settings(
        _env_file=None,
        google_api_key="AIzaFakeTestKey123456789012345",
        adzuna_app_id="test_id_1234",
        adzuna_app_key="test_key_5678",
        llm_model="gemini-2.5-flash",
    )
    app = create_app(settings=settings)
    client = TestClient(app)

    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["llm_model"] == "gemini-2.5-flash"
    assert payload["llm_configured"] is True
    assert payload["adzuna_configured"] is True
    assert payload["supported_markets"] == ["us", "in"]
    assert "AIzaFakeTestKey" not in response.text
    assert "test_key_5678" not in response.text


def test_cors_allows_configured_origin_and_blocks_unknown_origin() -> None:
    settings = Settings(
        _env_file=None,
        cors_origins=["http://localhost:5173"],
    )
    app = create_app(settings=settings)
    client = TestClient(app)

    allowed = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"

    disallowed = client.get("/api/health", headers={"Origin": "https://untrusted.example"})
    assert disallowed.status_code == 200
    assert disallowed.headers.get("access-control-allow-origin") is None
