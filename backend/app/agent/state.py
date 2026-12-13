"""Typed LangGraph state definition and reducers for Talent Market Scout."""

import operator
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

from app.schemas.agent import (
    ClarificationQuestion,
    ClarificationTurn,
    CurrencyCode,
    ExecutionStatus,
    GeographicScope,
    SearchPlan,
    SupportedCountry,
    WorkMode,
)


def _merge_unique_strings(
    existing: list[str] | None,
    updates: list[str] | None,
) -> list[str]:
    """Reducer that appends unique non-empty strings while preserving order."""
    merged: list[str] = list(existing or [])
    seen = set(merged)
    for item in updates or []:
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            merged.append(cleaned)
            seen.add(cleaned)
    return merged


class MarketScoutState(TypedDict, total=False):
    """Explicit typed state shared across all LangGraph workflow nodes."""

    # --- Request & parsed hiring requirements ---
    original_request: str
    """Raw natural-language hiring request supplied by the user."""

    run_overrides: dict[str, Any]
    """Optional structured filters or execution settings passed at run creation."""

    extracted_request: dict[str, Any] | None
    """Structured HiringRequest extracted strictly from original_request prior to filter reconciliation."""

    detected_conflicts: list[dict[str, Any]]
    """Active unresolved conflicts between original_request and explicit run_overrides."""

    geographic_scope: GeographicScope | None
    """Resolved geographic granularity ('city', 'state', or 'country') of parsed_location."""

    parsed_role: str | None
    """Normalized or extracted target job role."""

    parsed_location: str | None
    """Extracted city, state/region, or country name."""

    country: SupportedCountry | None
    """Adzuna market code ('us' or 'in') derived from location."""

    seniority: str | None
    """Target seniority level when explicitly provided or implied by title."""

    work_mode: WorkMode | None
    """Work arrangement ('onsite', 'hybrid', 'remote') when specified."""

    currency: CurrencyCode | None
    """Compensation currency ('USD' or 'INR') explicitly provided or inferred from country."""

    user_provided_fields: list[str]
    """Field names explicitly supplied by the user (distinguished from inferred defaults)."""

    inferred_defaults: dict[str, str]
    """Defaults inferred from context (e.g., currency from country) without inventing user constraints."""

    unsupported_country: str | None
    """Non-supported country name if detected during intake or clarification."""

    # --- Request validation & human-in-the-loop clarification ---
    is_request_clear: bool
    """Validation outcome controlling conditional routing to clarification or search planning."""

    validation_issues: list[str]
    """Human-readable descriptions of unresolved ambiguity detected by validate_request."""

    clarification_questions: list[ClarificationQuestion]
    """Targeted questions (1 to 3) queued for the human_clarification interrupt."""

    clarification_answers: dict[str, str]
    """Latest answers returned from the human_clarification interrupt."""

    clarification_history: Annotated[list[ClarificationTurn], operator.add]
    """Append-only log of clarification rounds (questions, answers, resolved fields)."""

    clarification_attempts: int
    """Counter of completed clarification rounds to enforce bounded retries."""

    max_clarification_attempts: int
    """Configurable maximum clarification rounds before proceeding with assumptions or failing."""

    # --- Search planning & optional approval ---
    plan_approval_enabled: bool
    """Feature flag enabling optional second interrupt() for user plan review/editing."""

    plan_approved: bool
    """Whether the SearchPlan passed approval and validation."""

    plan_review_response: dict[str, Any] | None
    """User decision and optional edits returned by the review_search_plan interrupt."""

    search_plan: SearchPlan | None
    """Validated Pydantic SearchPlan guiding downstream retrieval and relevance filtering."""

    search_retry_count: int
    """Number of search-broadening retries executed (Phase 3+)."""

    search_termination_reason: str | None
    """Explicit reason the search loop terminated (e.g., minimum_threshold_met, max_search_retries_exhausted, quota_exhausted)."""

    # --- Search agent, tools & collected postings (Phase 3+) ---
    tool_messages: Annotated[list[AnyMessage], add_messages]
    """LangChain message sequence for LLM search agent and tool execution loop."""

    tool_execution_metadata: Annotated[list[dict[str, Any]], operator.add]
    """Structured execution audit records from tools and pipeline stages (never includes secrets)."""

    tool_calls_used: int
    """Cumulative count of search_jobs tool calls executed in this run."""

    executed_search_queries: Annotated[list[str], _merge_unique_strings]
    """Canonical query keys already executed in this run for duplicate-query prevention."""

    broadening_guidance: str | None
    """Guidance injected by broaden_search for Retry 1 (titles) or Retry 2 (date range)."""

    broadening_history: list[dict[str, Any]]
    """Structured record of each search broadening attempt (reason, parameters, deltas)."""

    effective_max_days_old: int | None
    """Active max_days_old window (expanded only on Retry 2)."""

    fatal_provider_error: bool
    """True when an unrecoverable auth error or quota exhaustion halts further search calls."""

    raw_postings: Annotated[list[dict[str, Any]], operator.add]
    """Unfiltered normalized JobPosting dicts collected cumulatively across attempts."""

    fetched_posting_count: int
    """Cumulative count of raw postings fetched before deduplication."""

    relevant_postings: list[dict[str, Any]]
    """Deduplicated, relevance-filtered JobPosting dicts aligned with search_plan."""

    unique_posting_count: int
    """Count of unique postings remaining after deduplication."""

    duplicate_count: int
    """Count of duplicate postings removed during normalization."""

    rejected_posting_count: int
    """Count of unique postings excluded by relevance filtering."""

    rejection_reasons_summary: dict[str, int]
    """Aggregated counts of relevance rejection categories."""

    unanalyzed_posting_count: int
    """Relevant postings not analyzed due to partial batch failure or empty batch."""

    # --- Analysis, metrics & final intelligence brief (Phase 4) ---
    analysis_batches: list[list[dict[str, Any]]]
    """Token- and count-bounded sequential batches of relevant postings for LLM skill extraction."""

    analysis_coverage: dict[str, Any] | None
    """Batch execution coverage summary (succeeded/failed batches and analyzed posting count)."""

    batch_analysis_results: Annotated[list[dict[str, Any]], operator.add]
    """Structured LLM extraction outputs across posting batches."""

    computed_market_metrics: dict[str, Any] | None
    """Deterministic NumPy-calculated demand, compensation, skill, confidence, and outlook metrics."""

    final_market_brief: dict[str, Any] | None
    """Final validated MarketBrief Pydantic dictionary."""

    # --- Transparency & run lifecycle ---
    assumptions: Annotated[list[str], _merge_unique_strings]
    """Accumulated transparent assumptions documented across workflow stages."""

    warnings: Annotated[list[str], _merge_unique_strings]
    """Accumulated non-fatal warnings and phase boundary notices."""

    execution_status: ExecutionStatus
    """Current lifecycle status ('running', 'awaiting_clarification', 'awaiting_plan_approval', 'completed', 'failed', 'cancelled')."""

    pipeline_stage: str
    """Last executed workflow node identifier."""

    error_message: str | None
    """Sanitized failure reason when execution_status is 'failed'."""
