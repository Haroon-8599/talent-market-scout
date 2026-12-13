"""Adzuna Jobs API client implementing JobsProvider with quota, retry, and error handling."""

import asyncio
from collections.abc import Callable
import logging
import time
from typing import Any, Literal

import httpx
from pydantic import ValidationError

from app.core.config import ConfigurationError, Settings, get_settings
from app.core.logging import redact_text
from app.schemas.adzuna import AdzunaJob, AdzunaSearchResponse, SalaryMetadataSummary
from app.schemas.jobs import JobPosting, ProviderSearchResult
from app.services.jobs_provider import (
    JobsProviderError,
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    QuotaTracker,
)

logger = logging.getLogger(__name__)

SupportedMarket = Literal["us", "in"]

MARKET_METADATA: dict[str, dict[str, str]] = {
    "us": {"name": "United States", "currency": "USD"},
    "in": {"name": "India", "currency": "INR"},
}

_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
_AUTH_ERROR_STATUS_CODES = {401, 403}


class AdzunaAPIError(JobsProviderError):
    """Raised when an Adzuna API request fails or returns an invalid payload."""


class AdzunaAuthError(AdzunaAPIError, ProviderAuthError):
    """Adzuna-specific authentication error (401/403), never retried."""


class AdzunaRateLimitError(AdzunaAPIError, ProviderRateLimitError):
    """Adzuna-specific rate limit error (429)."""


class AdzunaTimeoutError(AdzunaAPIError, ProviderTimeoutError):
    """Adzuna-specific timeout error."""


def _classify_salary_prediction(value: str | int | bool | None) -> Literal["explicit", "predicted", "unknown"]:
    if isinstance(value, bool):
        return "predicted" if value else "explicit"
    if isinstance(value, int):
        if value == 1:
            return "predicted"
        if value == 0:
            return "explicit"
        return "unknown"
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in {"1", "true", "yes"}:
            return "predicted"
        if norm in {"0", "false", "no"}:
            return "explicit"
    return "unknown"


def _parse_retry_after(header_value: str | None) -> float | None:
    if not header_value:
        return None
    try:
        parsed = float(header_value.strip())
        return max(0.0, parsed)
    except ValueError:
        return None


def _normalize_adzuna_job(job: AdzunaJob, *, market: SupportedMarket) -> JobPosting:
    """Convert raw AdzunaJob into normalized JobPosting without fabricating missing fields.

    Per Adzuna API documentation, `salary_min` and `salary_max` represent annualized
    compensation in the target country's local currency (`USD` for `us`, `INR` for `in`).
    """
    has_salary = job.salary_min is not None or job.salary_max is not None
    salary_currency = MARKET_METADATA[market]["currency"] if has_salary else None
    salary_period = "annual" if has_salary else "unknown"

    if not has_salary:
        prediction_status: Literal["explicit", "predicted", "unknown"] = "unknown"
    else:
        prediction_status = _classify_salary_prediction(job.salary_is_predicted)

    emp_parts = [
        part.strip()
        for part in (job.contract_time, job.contract_type)
        if isinstance(part, str) and part.strip()
    ]
    employment_type = " / ".join(dict.fromkeys(emp_parts)) if emp_parts else None

    employer = (
        job.company.display_name.strip()
        if job.company and job.company.display_name and job.company.display_name.strip()
        else None
    )
    location = (
        job.location.display_name.strip()
        if job.location and job.location.display_name and job.location.display_name.strip()
        else None
    )
    description = job.description.strip() if job.description and job.description.strip() else None
    original_url = job.redirect_url.strip() if job.redirect_url and job.redirect_url.strip() else None

    return JobPosting(
        provider_job_id=str(job.id),
        title=job.title.strip(),
        employer=employer,
        location=location,
        country=market,
        posting_date=job.created,
        description=description,
        salary_min=float(job.salary_min) if job.salary_min is not None else None,
        salary_max=float(job.salary_max) if job.salary_max is not None else None,
        salary_currency=salary_currency,
        salary_period=salary_period,
        salary_prediction_status=prediction_status,
        employment_type=employment_type,
        source_provider="adzuna",
        original_url=original_url,
    )


def summarize_salary_metadata(
    response: AdzunaSearchResponse,
    market: str,
) -> SalaryMetadataSummary:
    """Summarize salary field availability and observed bounds for a search response."""
    market_key = market.lower()
    currency_code = MARKET_METADATA.get(market_key, {}).get("currency", "UNKNOWN")

    jobs_with_min = 0
    jobs_with_max = 0
    jobs_with_both = 0
    predicted_count = 0
    explicit_count = 0
    observed_values: list[float] = []

    for job in response.results:
        has_min = job.salary_min is not None
        has_max = job.salary_max is not None
        if has_min:
            jobs_with_min += 1
            observed_values.append(float(job.salary_min))  # type: ignore[arg-type]
        if has_max:
            jobs_with_max += 1
            observed_values.append(float(job.salary_max))  # type: ignore[arg-type]
        if has_min and has_max:
            jobs_with_both += 1

        if has_min or has_max:
            status_pred = _classify_salary_prediction(job.salary_is_predicted)
            if status_pred == "predicted":
                predicted_count += 1
            elif status_pred == "explicit":
                explicit_count += 1

    return SalaryMetadataSummary(
        market=market_key,
        currency_code=currency_code,
        total_results=response.count,
        sample_size=len(response.results),
        jobs_with_salary_min=jobs_with_min,
        jobs_with_salary_max=jobs_with_max,
        jobs_with_both_bounds=jobs_with_both,
        predicted_salary_count=predicted_count,
        explicit_salary_count=explicit_count,
        mean_reported=response.mean,
        min_observed=min(observed_values) if observed_values else None,
        max_observed=max(observed_values) if observed_values else None,
    )


class AdzunaClient:
    """HTTPX client for querying Adzuna job postings safely."""

    provider_name: str = "adzuna"
    supported_countries: frozenset[str] = frozenset({"us", "in"})

    def __init__(
        self,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        sync_transport: httpx.BaseTransport | None = None,
        quota_tracker: QuotaTracker | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._transport = transport
        self._sync_transport = sync_transport
        self._quota_tracker = quota_tracker
        self._sleep_fn = sleep_fn or time.sleep

    def _ensure_configured(self) -> tuple[str, str]:
        if not self._settings.has_adzuna_credentials:
            raise ConfigurationError(
                "Adzuna credentials are missing. Set ADZUNA_APP_ID and ADZUNA_APP_KEY."
            )
        app_id = self._settings.adzuna_app_id.get_secret_value().strip()  # type: ignore[union-attr]
        app_key = self._settings.adzuna_app_key.get_secret_value().strip()  # type: ignore[union-attr]
        return app_id, app_key

    def _redact(self, message: str) -> str:
        return redact_text(message, self._settings.secret_values())

    def _prepare_request(
        self,
        *,
        country: str,
        what: str,
        page: int,
        results_per_page: int,
        max_days_old: int | None,
        where: str | None,
    ) -> tuple[SupportedMarket, str, dict[str, Any]]:
        market = country.lower().strip()
        if market not in MARKET_METADATA:
            raise ValueError(
                f"Unsupported market '{country}'. Expected one of: {sorted(MARKET_METADATA)}."
            )
        if page < 1:
            raise ValueError("Page number must be >= 1.")
        if results_per_page < 1:
            raise ValueError("results_per_page must be >= 1.")

        app_id, app_key = self._ensure_configured()
        base_url = self._settings.adzuna_base_url.rstrip("/")
        endpoint = f"{base_url}/{market}/search/{page}"

        params: dict[str, Any] = {
            "app_id": app_id,
            "app_key": app_key,
            "what": what,
            "results_per_page": results_per_page,
            "content-type": "application/json",
        }
        if max_days_old is not None:
            params["max_days_old"] = max_days_old
        if where:
            params["where"] = where

        return market, endpoint, params  # type: ignore[return-value]

    def _handle_http_status_error(
        self,
        *,
        status: int,
        body_text: str,
        market: str,
        retry_after: float | None,
    ) -> JobsProviderError:
        if self._quota_tracker is not None:
            self._quota_tracker.record_error()
        detail = self._redact(body_text[:300])
        if status in _AUTH_ERROR_STATUS_CODES:
            return AdzunaAuthError(
                f"Adzuna authentication failed (HTTP {status}) for market '{market}': {detail}"
            )
        if status == 429:
            return AdzunaRateLimitError(
                f"Adzuna rate limit exceeded (HTTP 429) for market '{market}': {detail}",
                retry_after_seconds=retry_after,
            )
        return AdzunaAPIError(
            f"Adzuna API returned HTTP {status} for market '{market}': {detail}",
            retryable=status in _RETRYABLE_STATUS_CODES,
        )

    def _compute_backoff(self, attempt: int, retry_after: float | None) -> float:
        if retry_after is not None:
            return min(retry_after, 10.0)
        return min(0.5 * attempt, 5.0)

    def _reserve_quota_if_enabled(self) -> None:
        if self._quota_tracker is not None:
            self._quota_tracker.reserve_request()

    def _parse_response(self, response: httpx.Response, market: str) -> AdzunaSearchResponse:
        try:
            payload = response.json()
        except ValueError as exc:
            if self._quota_tracker is not None:
                self._quota_tracker.record_error()
            raise AdzunaAPIError(
                f"Adzuna API returned invalid JSON for market '{market}'.",
                retryable=False,
            ) from exc

        try:
            return AdzunaSearchResponse.model_validate(payload)
        except ValidationError as exc:
            if self._quota_tracker is not None:
                self._quota_tracker.record_error()
            raise AdzunaAPIError(
                f"Adzuna response validation failed for market '{market}': {exc}",
                retryable=False,
            ) from exc

    async def search_jobs(
        self,
        *,
        country: str,
        what: str,
        page: int = 1,
        results_per_page: int = 10,
        max_days_old: int | None = None,
        where: str | None = None,
    ) -> AdzunaSearchResponse:
        """Query Adzuna search endpoint asynchronously and validate the returned response."""
        market, endpoint, params = self._prepare_request(
            country=country,
            what=what,
            page=page,
            results_per_page=results_per_page,
            max_days_old=max_days_old,
            where=where,
        )

        max_attempts = max(1, self._settings.max_api_retries + 1)
        last_error: Exception | None = None

        async with httpx.AsyncClient(
            timeout=self._settings.api_timeout_seconds,
            transport=self._transport,
        ) as client:
            for attempt in range(1, max_attempts + 1):
                try:
                    self._reserve_quota_if_enabled()
                    logger.info(
                        "Querying Adzuna jobs API (market=%s, page=%s, results_per_page=%s, attempt=%s/%s)",
                        market,
                        page,
                        results_per_page,
                        attempt,
                        max_attempts,
                    )
                    response = await client.get(endpoint, params=params)
                    if response.status_code in _AUTH_ERROR_STATUS_CODES:
                        raise self._handle_http_status_error(
                            status=response.status_code,
                            body_text=response.text,
                            market=market,
                            retry_after=None,
                        )
                    if response.status_code == 429 and self._quota_tracker is not None:
                        self._quota_tracker.record_rate_limit()
                    if response.status_code in _RETRYABLE_STATUS_CODES and attempt < max_attempts:
                        retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                        await asyncio.sleep(self._compute_backoff(attempt, retry_after))
                        continue
                    if response.status_code >= 400:
                        retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                        raise self._handle_http_status_error(
                            status=response.status_code,
                            body_text=response.text,
                            market=market,
                            retry_after=retry_after,
                        )
                    return self._parse_response(response, market)
                except JobsProviderError:
                    raise
                except httpx.TimeoutException as exc:
                    last_error = exc
                    if self._quota_tracker is not None:
                        self._quota_tracker.record_error()
                    if attempt < max_attempts:
                        await asyncio.sleep(self._compute_backoff(attempt, None))
                        continue
                    raise AdzunaTimeoutError(
                        f"Adzuna API timed out after {max_attempts} attempts for market '{market}'."
                    ) from exc
                except httpx.RequestError as exc:
                    last_error = exc
                    if self._quota_tracker is not None:
                        self._quota_tracker.record_error()
                    if attempt < max_attempts:
                        await asyncio.sleep(self._compute_backoff(attempt, None))
                        continue

        safe_reason = self._redact(str(last_error)) if last_error else "Unknown transport error"
        raise AdzunaAPIError(
            f"Adzuna API request failed after {max_attempts} attempts for market '{market}': {safe_reason}",
            retryable=True,
        )

    def search_jobs_sync(
        self,
        *,
        country: str,
        what: str,
        page: int = 1,
        results_per_page: int = 10,
        max_days_old: int | None = None,
        where: str | None = None,
    ) -> AdzunaSearchResponse:
        """Query Adzuna search endpoint synchronously with identical retry and redaction."""
        market, endpoint, params = self._prepare_request(
            country=country,
            what=what,
            page=page,
            results_per_page=results_per_page,
            max_days_old=max_days_old,
            where=where,
        )

        max_attempts = max(1, self._settings.max_api_retries + 1)
        last_error: Exception | None = None

        with httpx.Client(
            timeout=self._settings.api_timeout_seconds,
            transport=self._sync_transport,
        ) as client:
            for attempt in range(1, max_attempts + 1):
                try:
                    self._reserve_quota_if_enabled()
                    logger.info(
                        "Querying Adzuna jobs API (market=%s, page=%s, results_per_page=%s, attempt=%s/%s)",
                        market,
                        page,
                        results_per_page,
                        attempt,
                        max_attempts,
                    )
                    response = client.get(endpoint, params=params)
                    if response.status_code in _AUTH_ERROR_STATUS_CODES:
                        raise self._handle_http_status_error(
                            status=response.status_code,
                            body_text=response.text,
                            market=market,
                            retry_after=None,
                        )
                    if response.status_code == 429 and self._quota_tracker is not None:
                        self._quota_tracker.record_rate_limit()
                    if response.status_code in _RETRYABLE_STATUS_CODES and attempt < max_attempts:
                        retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                        self._sleep_fn(self._compute_backoff(attempt, retry_after))
                        continue
                    if response.status_code >= 400:
                        retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                        raise self._handle_http_status_error(
                            status=response.status_code,
                            body_text=response.text,
                            market=market,
                            retry_after=retry_after,
                        )
                    return self._parse_response(response, market)
                except JobsProviderError:
                    raise
                except httpx.TimeoutException as exc:
                    last_error = exc
                    if self._quota_tracker is not None:
                        self._quota_tracker.record_error()
                    if attempt < max_attempts:
                        self._sleep_fn(self._compute_backoff(attempt, None))
                        continue
                    raise AdzunaTimeoutError(
                        f"Adzuna API timed out after {max_attempts} attempts for market '{market}'."
                    ) from exc
                except httpx.RequestError as exc:
                    last_error = exc
                    if self._quota_tracker is not None:
                        self._quota_tracker.record_error()
                    if attempt < max_attempts:
                        self._sleep_fn(self._compute_backoff(attempt, None))
                        continue

        safe_reason = self._redact(str(last_error)) if last_error else "Unknown transport error"
        raise AdzunaAPIError(
            f"Adzuna API request failed after {max_attempts} attempts for market '{market}': {safe_reason}",
            retryable=True,
        )

    async def search_postings(
        self,
        *,
        job_title: str,
        country: str,
        location: str | None = None,
        page: int = 1,
        results_per_page: int = 30,
        max_days_old: int | None = None,
    ) -> ProviderSearchResult:
        """Async JobsProvider method returning normalized JobPosting records."""
        market = country.lower().strip()
        raw_response = await self.search_jobs(
            country=market,
            what=job_title,
            page=page,
            results_per_page=results_per_page,
            max_days_old=max_days_old,
            where=location,
        )
        postings = [
            _normalize_adzuna_job(item, market=market)  # type: ignore[arg-type]
            for item in raw_response.results
        ]
        return ProviderSearchResult(
            provider=self.provider_name,
            country=market,  # type: ignore[arg-type]
            query_used=job_title,
            location_used=location,
            page=page,
            results_per_page=results_per_page,
            max_days_old=max_days_old,
            total_available=raw_response.count,
            mean_salary_reported=raw_response.mean,
            postings=postings,
        )

    def search_postings_sync(
        self,
        *,
        job_title: str,
        country: str,
        location: str | None = None,
        page: int = 1,
        results_per_page: int = 30,
        max_days_old: int | None = None,
    ) -> ProviderSearchResult:
        """Sync JobsProvider method returning normalized JobPosting records."""
        market = country.lower().strip()
        raw_response = self.search_jobs_sync(
            country=market,
            what=job_title,
            page=page,
            results_per_page=results_per_page,
            max_days_old=max_days_old,
            where=location,
        )
        postings = [
            _normalize_adzuna_job(item, market=market)  # type: ignore[arg-type]
            for item in raw_response.results
        ]
        return ProviderSearchResult(
            provider=self.provider_name,
            country=market,  # type: ignore[arg-type]
            query_used=job_title,
            location_used=location,
            page=page,
            results_per_page=results_per_page,
            max_days_old=max_days_old,
            total_available=raw_response.count,
            mean_salary_reported=raw_response.mean,
            postings=postings,
        )
