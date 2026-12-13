"""LangChain search_jobs tool and plan-aligned argument validation."""

import json
import re
from typing import Any

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.schemas.agent import SearchPlan, SupportedCountry
from app.services.jobs_provider import JobsProvider


class ToolArgumentValidationError(ValueError):
    """Raised when model-generated search_jobs arguments violate the SearchPlan."""


class SearchJobsInput(BaseModel):
    """Validated input parameters for the LangChain `search_jobs` tool."""

    job_title: str = Field(
        min_length=2,
        max_length=120,
        description="Target job title or search keywords aligned with the approved SearchPlan.",
    )
    location: str | None = Field(
        default=None,
        max_length=120,
        description="Target city, state, or region within the approved country.",
    )
    country: SupportedCountry = Field(
        description="Two-letter Adzuna country market code ('us' or 'in').",
    )
    page: int = Field(
        default=1,
        ge=1,
        le=5,
        description="1-indexed results page number (bounded pagination).",
    )
    results_per_page: int = Field(
        default=30,
        ge=1,
        le=50,
        description="Number of postings to retrieve per page (1 to 50).",
    )
    max_days_old: int = Field(
        default=30,
        ge=1,
        le=365,
        description="Maximum age of postings in days.",
    )


_COUNTRY_WIDE_LOCATIONS = {"us", "usa", "united states", "united states of america", "in", "india"}

_LOCATION_EQUIVALENTS: dict[str, set[str]] = {
    "bangalore": {"bangalore", "bengaluru"},
    "bengaluru": {"bangalore", "bengaluru"},
    "mumbai": {"mumbai", "bombay"},
    "gurgaon": {"gurgaon", "gurugram"},
    "gurugram": {"gurgaon", "gurugram"},
    "texas": {"texas", "tx"},
}


def canonical_query_key(
    *,
    provider: str,
    country: str,
    job_title: str,
    location: str | None,
    page: int,
    results_per_page: int,
    max_days_old: int,
) -> str:
    """Create a deterministic normalized key to detect duplicate queries within a run."""
    norm_title = re.sub(r"\s+", " ", job_title.strip().lower())
    norm_loc = re.sub(r"\s+", " ", (location or "").strip().lower())
    return f"{provider}:{country.lower()}:{norm_title}:{norm_loc}:p{page}:n{results_per_page}:d{max_days_old}"


def validate_tool_args_against_plan(
    raw_args: dict[str, Any],
    plan: SearchPlan,
    *,
    search_retry_count: int,
    settings: Settings,
) -> SearchJobsInput:
    """Validate and bound LLM-chosen tool arguments against the approved SearchPlan."""
    parsed = SearchJobsInput.model_validate(raw_args)

    if parsed.country != plan.country:
        raise ToolArgumentValidationError(
            f"Tool argument country='{parsed.country}' does not match approved SearchPlan country='{plan.country}'."
        )

    plan_loc_norm = plan.location.strip().lower()
    arg_loc = parsed.location.strip() if parsed.location and parsed.location.strip() else None

    is_country_wide = (
        getattr(plan, "geographic_scope", None) == "country"
        or plan_loc_norm in _COUNTRY_WIDE_LOCATIONS
    )
    if is_country_wide:
        # Country-wide searches allow None or the country name itself, never a random foreign city.
        if arg_loc and arg_loc.lower() not in _COUNTRY_WIDE_LOCATIONS:
            if plan_loc_norm not in arg_loc.lower():
                raise ToolArgumentValidationError(
                    f"Tool argument location='{arg_loc}' narrows or changes country-wide SearchPlan location='{plan.location}'."
                )
        resolved_location = None if (arg_loc is None or arg_loc.lower() in _COUNTRY_WIDE_LOCATIONS) else arg_loc
    else:
        if arg_loc is None:
            resolved_location = plan.location
        else:
            arg_loc_norm = arg_loc.lower()
            equivalents = _LOCATION_EQUIVALENTS.get(plan_loc_norm, {plan_loc_norm})
            is_equivalent = any(
                eq in arg_loc_norm or arg_loc_norm in eq for eq in equivalents
            )
            if not is_equivalent:
                raise ToolArgumentValidationError(
                    f"Tool argument location='{arg_loc}' conflicts with approved SearchPlan location='{plan.location}'."
                )
            resolved_location = arg_loc

    # Validate role alignment: at least one significant term from canonical_role or variants must appear.
    allowed_phrases = [plan.canonical_role, *plan.relevant_title_variants]
    allowed_tokens = {
        tok
        for phrase in allowed_phrases
        for tok in re.findall(r"[a-z0-9+#]{2,}", phrase.lower())
        if tok not in {"and", "the", "for", "with", "in", "of", "senior", "junior", "mid", "staff", "lead", "remote"}
    }
    query_tokens = set(re.findall(r"[a-z0-9+#]{2,}", parsed.job_title.lower()))
    if allowed_tokens and not (query_tokens & allowed_tokens):
        raise ToolArgumentValidationError(
            f"Tool argument job_title='{parsed.job_title}' does not align with approved role '{plan.canonical_role}'."
        )

    bounded_page = min(max(1, parsed.page), settings.max_pages_per_query)
    bounded_results = min(max(1, parsed.results_per_page), settings.results_per_page_limit)

    max_allowed_days = (
        settings.max_expanded_date_range_days
        if search_retry_count >= 2
        else plan.date_range_days
    )
    bounded_days = min(max(1, parsed.max_days_old), max_allowed_days)

    return SearchJobsInput(
        job_title=parsed.job_title.strip(),
        location=resolved_location,
        country=parsed.country,
        page=bounded_page,
        results_per_page=bounded_results,
        max_days_old=bounded_days,
    )


def create_search_jobs_tool(provider: JobsProvider) -> BaseTool:
    """Create the LangChain @tool named `search_jobs` bound to a JobsProvider."""

    @tool("search_jobs", args_schema=SearchJobsInput)
    def search_jobs(
        job_title: str,
        country: SupportedCountry,
        location: str | None = None,
        page: int = 1,
        results_per_page: int = 30,
        max_days_old: int = 30,
    ) -> str:
        """Search live job postings from the configured JobsProvider using validated parameters."""
        result = provider.search_postings_sync(
            job_title=job_title,
            country=country,
            location=location,
            page=page,
            results_per_page=results_per_page,
            max_days_old=max_days_old,
        )
        return json.dumps(result.model_dump(mode="json"))

    return search_jobs
