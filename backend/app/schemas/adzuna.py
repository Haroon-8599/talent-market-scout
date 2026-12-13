"""Pydantic schemas validating Adzuna Jobs API payloads and salary metadata."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AdzunaLocation(BaseModel):
    """Job location metadata returned by Adzuna."""

    model_config = ConfigDict(extra="ignore")

    display_name: str | None = None
    area: list[str] = Field(default_factory=list)


class AdzunaCompany(BaseModel):
    """Employer metadata returned by Adzuna."""

    model_config = ConfigDict(extra="ignore")

    display_name: str | None = None


class AdzunaCategory(BaseModel):
    """Job category metadata returned by Adzuna."""

    model_config = ConfigDict(extra="ignore")

    label: str | None = None
    tag: str | None = None


class AdzunaJob(BaseModel):
    """Validated subset of an individual Adzuna job posting."""

    model_config = ConfigDict(extra="ignore")

    id: str | int
    title: str
    description: str | None = None
    created: datetime | str | None = None
    redirect_url: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_is_predicted: str | int | bool | None = None
    contract_type: str | None = None
    contract_time: str | None = None
    location: AdzunaLocation | None = None
    company: AdzunaCompany | None = None
    category: AdzunaCategory | None = None


class AdzunaSearchResponse(BaseModel):
    """Validated response envelope from `/v1/api/jobs/{country}/search/{page}`."""

    model_config = ConfigDict(extra="ignore")

    count: int = Field(ge=0)
    mean: float | None = None
    results: list[AdzunaJob] = Field(default_factory=list)
    extra_fields: dict[str, Any] = Field(default_factory=dict, exclude=True)


class SalaryMetadataSummary(BaseModel):
    """Summary of salary coverage and bounds observed in an Adzuna response."""

    market: str
    currency_code: str
    total_results: int
    sample_size: int
    jobs_with_salary_min: int
    jobs_with_salary_max: int
    jobs_with_both_bounds: int
    predicted_salary_count: int
    explicit_salary_count: int
    mean_reported: float | None = None
    min_observed: float | None = None
    max_observed: float | None = None
