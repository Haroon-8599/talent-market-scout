"""Lightweight JobsProvider protocol, error hierarchy, and quota tracker."""

from dataclasses import dataclass, field
import threading
from typing import Protocol, runtime_checkable

from app.schemas.jobs import ProviderSearchResult


class JobsProviderError(RuntimeError):
    """Base error raised by job provider clients."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class ProviderAuthError(JobsProviderError):
    """Raised on invalid or unauthorized provider credentials (never retried)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=False)


class ProviderRateLimitError(JobsProviderError):
    """Raised when provider rate limits (HTTP 429) persist after bounded backoff."""

    def __init__(self, message: str, *, retry_after_seconds: float | None = None) -> None:
        super().__init__(message, retryable=True)
        self.retry_after_seconds = retry_after_seconds


class ProviderTimeoutError(JobsProviderError):
    """Raised when provider requests time out after bounded retries."""

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=True)


class QuotaExceededError(JobsProviderError):
    """Raised when live request budget or per-run call cap is reached."""

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=False)


class DuplicateQueryError(JobsProviderError):
    """Raised when an identical normalized search query has already been executed."""

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=False)


@runtime_checkable
class JobsProvider(Protocol):
    """Extensible interface for live job posting providers (Adzuna primary)."""

    provider_name: str
    supported_countries: frozenset[str]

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
        """Execute an async job search and return normalized postings."""
        ...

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
        """Execute a synchronous job search and return normalized postings."""
        ...


@dataclass
class QuotaTracker:
    """Thread-safe tracker enforcing live request budgets and usage observability."""

    budget_limit: int = 25
    requests_used: int = 0
    rate_limit_hits: int = 0
    errors_recorded: int = 0
    duplicate_queries_blocked: int = 0
    _seen_global_queries: set[str] = field(default_factory=set)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def remaining_budget(self) -> int:
        with self._lock:
            return max(0, self.budget_limit - self.requests_used)

    def reserve_request(self) -> int:
        """Reserve one live request slot against the configured budget."""
        with self._lock:
            if self.requests_used >= self.budget_limit:
                raise QuotaExceededError(
                    f"Live API request budget exhausted ({self.requests_used}/{self.budget_limit})."
                )
            self.requests_used += 1
            return self.requests_used

    def record_rate_limit(self) -> None:
        with self._lock:
            self.rate_limit_hits += 1

    def record_error(self) -> None:
        with self._lock:
            self.errors_recorded += 1

    def record_duplicate_blocked(self) -> None:
        with self._lock:
            self.duplicate_queries_blocked += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "budget_limit": self.budget_limit,
                "requests_used": self.requests_used,
                "remaining_budget": max(0, self.budget_limit - self.requests_used),
                "rate_limit_hits": self.rate_limit_hits,
                "errors_recorded": self.errors_recorded,
                "duplicate_queries_blocked": self.duplicate_queries_blocked,
            }
