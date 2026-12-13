"""Normalized job posting schemas, provider results, and relevance filtering models."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.agent import SupportedCountry

SalaryPeriod = Literal["annual", "monthly", "weekly", "hourly", "unknown"]
SalaryPredictionStatus = Literal["explicit", "predicted", "unknown"]
CompatibilityStatus = Literal["matched", "unknown", "mismatch", "not_applicable"]


class JobPosting(BaseModel):
    """Normalized job posting schema shared across providers and analysis stages.

    Missing provider attributes are preserved as `None` (or `"unknown"` for enum
    status fields) and are never fabricated.
    """

    provider_job_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    employer: str | None = None
    location: str | None = None
    country: SupportedCountry
    posting_date: datetime | str | None = None
    description: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    salary_period: SalaryPeriod = "unknown"
    salary_prediction_status: SalaryPredictionStatus = "unknown"
    employment_type: str | None = None
    source_provider: str = "adzuna"
    original_url: str | None = None

    # Phase 3 processing metadata
    canonical_url: str | None = None
    relevance_status: Literal["pending", "relevant", "rejected"] = "pending"
    relevance_attributes: dict[str, CompatibilityStatus] = Field(default_factory=dict)
    rejection_reasons: list[str] = Field(default_factory=list)


class ProviderSearchResult(BaseModel):
    """Normalized search page payload returned by a JobsProvider implementation."""

    provider: str
    country: SupportedCountry
    query_used: str
    location_used: str | None = None
    page: int = Field(ge=1)
    results_per_page: int = Field(ge=1)
    max_days_old: int | None = None
    total_available: int = Field(ge=0)
    mean_salary_reported: float | None = None
    postings: list[JobPosting] = Field(default_factory=list)


class RelevanceClassificationItem(BaseModel):
    """LLM classification verdict for a single borderline posting."""

    provider_job_id: str
    role_compatible: bool
    reason: str


class RelevanceClassificationBatch(BaseModel):
    """Bounded batch LLM classification output for ambiguous job titles."""

    decisions: list[RelevanceClassificationItem] = Field(default_factory=list)
