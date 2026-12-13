"""Unit tests for AdzunaClient using synthetic HTTPX MockTransport fixtures."""

import json

import httpx
import pytest

from app.core.config import ConfigurationError, Settings
from app.services.adzuna_client import (
    AdzunaAPIError,
    AdzunaClient,
    summarize_salary_metadata,
)


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,
        adzuna_app_id="synthetic_id_1234",
        adzuna_app_key="synthetic_key_9999",
        max_api_retries=0,
    )


@pytest.mark.asyncio
async def test_adzuna_client_parses_us_and_india_responses() -> None:
    captured_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_paths.append(request.url.path)
        if "/in/" in request.url.path:
            payload = {
                "count": 240,
                "mean": 2150000.0,
                "results": [
                    {
                        "id": "in-1",
                        "title": "Senior Python Engineer",
                        "salary_min": 1800000.0,
                        "salary_max": 2600000.0,
                        "salary_is_predicted": "0",
                        "location": {"display_name": "Bengaluru, Karnataka", "area": ["India", "Karnataka"]},
                        "company": {"display_name": "Example Tech"},
                    }
                ],
            }
        else:
            payload = {
                "count": 500,
                "mean": 155000.0,
                "results": [
                    {
                        "id": "us-1",
                        "title": "Staff ML Engineer",
                        "salary_min": 150000.0,
                        "salary_max": 190000.0,
                        "salary_is_predicted": "1",
                        "location": {"display_name": "Austin, TX", "area": ["US", "Texas"]},
                        "company": {"display_name": "Cloud Labs"},
                    },
                    {
                        "id": "us-2",
                        "title": "Backend Engineer",
                        "salary_min": None,
                        "salary_max": None,
                        "salary_is_predicted": "0",
                    },
                ],
            }
        return httpx.Response(200, content=json.dumps(payload))

    client = AdzunaClient(
        settings=_make_settings(),
        transport=httpx.MockTransport(handler),
    )

    us_resp = await client.search_jobs(country="us", what="engineer", results_per_page=10)
    in_resp = await client.search_jobs(country="in", what="engineer", results_per_page=10)

    assert "/v1/api/jobs/us/search/1" in captured_paths[0]
    assert "/v1/api/jobs/in/search/1" in captured_paths[1]

    us_summary = summarize_salary_metadata(us_resp, market="us")
    assert us_summary.currency_code == "USD"
    assert us_summary.sample_size == 2
    assert us_summary.jobs_with_both_bounds == 1
    assert us_summary.predicted_salary_count == 1
    assert us_summary.min_observed == 150000.0
    assert us_summary.max_observed == 190000.0

    in_summary = summarize_salary_metadata(in_resp, market="in")
    assert in_summary.currency_code == "INR"
    assert in_summary.explicit_salary_count == 1


@pytest.mark.asyncio
async def test_adzuna_client_rejects_unsupported_market_and_missing_creds() -> None:
    client = AdzunaClient(settings=Settings(_env_file=None))
    with pytest.raises(ValueError, match="Unsupported market"):
        await client.search_jobs(country="uk", what="engineer")

    with pytest.raises(ConfigurationError):
        await client.search_jobs(country="us", what="engineer")


@pytest.mark.asyncio
async def test_adzuna_client_redacts_secrets_on_http_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            text="Unauthorized for app_id=synthetic_id_1234 and app_key=synthetic_key_9999",
        )

    client = AdzunaClient(
        settings=_make_settings(),
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(AdzunaAPIError) as exc_info:
        await client.search_jobs(country="us", what="engineer")

    message = str(exc_info.value)
    assert "synthetic_id_1234" not in message
    assert "synthetic_key_9999" not in message
