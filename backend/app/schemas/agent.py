"""Pydantic schemas for LangGraph hiring intake, clarification, planning, and run APIs."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

ExecutionStatus = Literal[
    "running",
    "awaiting_clarification",
    "awaiting_plan_approval",
    "completed",
    "failed",
    "cancelled",
]

SupportedCountry = Literal["us", "in"]
WorkMode = Literal["onsite", "hybrid", "remote"]
CurrencyCode = Literal["USD", "INR"]
GeographicScope = Literal["city", "state", "country"]


class ConflictRecord(BaseModel):
    """Material conflict detected between natural-language request and explicit UI filters."""

    field: Literal["role", "location", "seniority", "work_mode", "currency"]
    request_value: str
    filter_value: str
    description: str
    options: list[str] = Field(default_factory=list)


class HiringRequest(BaseModel):
    """Structured hiring request extracted from natural language."""

    role: str | None = Field(
        default=None,
        description="Extracted job role or title, or None if not stated.",
    )
    location: str | None = Field(
        default=None,
        description="Extracted city, state, region, or country name, or None if omitted.",
    )
    country: SupportedCountry | None = Field(
        default=None,
        description="Normalized Adzuna market code ('us' or 'in') when location maps clearly.",
    )
    unsupported_country: str | None = Field(
        default=None,
        description="Country name if the user explicitly requested a market outside 'us' and 'in'.",
    )
    seniority: str | None = Field(
        default=None,
        description="Seniority level ONLY if explicitly stated or clearly implied by title (e.g., Senior, Staff, Junior).",
    )
    work_mode: WorkMode | None = Field(
        default=None,
        description="Work mode ('onsite', 'hybrid', 'remote') ONLY if explicitly stated.",
    )
    currency: CurrencyCode | None = Field(
        default=None,
        description="Currency ('USD' or 'INR') explicitly mentioned or inferred from country.",
    )
    user_provided_fields: list[str] = Field(
        default_factory=list,
        description="Field names explicitly provided by the user in the request.",
    )
    inferred_defaults: dict[str, str] = Field(
        default_factory=dict,
        description="Defaults inferred from context (e.g., currency inferred from country).",
    )


class ClarificationQuestion(BaseModel):
    """Targeted clarification question presented during human-in-the-loop pause."""

    id: str = Field(description="Stable field or question identifier (e.g., 'role_specialization', 'conflict_location').")
    question: str = Field(description="Clear, concise question for the hiring user.")
    reason: str = Field(description="Why this clarification reduces search ambiguity.")
    suggested_options: list[str] = Field(
        default_factory=list,
        description="Optional example choices to help the user answer quickly.",
    )
    conflict_field: str | None = Field(
        default=None,
        description="Field name when this question resolves a material request/filter conflict.",
    )
    request_value: str | None = Field(
        default=None,
        description="Value parsed from the natural-language request.",
    )
    filter_value: str | None = Field(
        default=None,
        description="Conflicting value selected in optional structured filters.",
    )


class ClarificationTurn(BaseModel):
    """Recorded single round of clarification questions and user answers."""

    attempt: int = Field(ge=1)
    questions: list[ClarificationQuestion]
    answers: dict[str, str]
    resolved_fields: list[str] = Field(default_factory=list)


class ClarificationMergeOutput(BaseModel):
    """Structured interpretation of user clarification answers."""

    role: str | None = Field(
        default=None,
        description="Updated role if user clarified or narrowed the target role; otherwise None.",
    )
    location: str | None = Field(
        default=None,
        description="Updated location if user clarified location; otherwise None.",
    )
    country: SupportedCountry | None = Field(
        default=None,
        description="Updated country ('us' or 'in') if clarified; otherwise None.",
    )
    unsupported_country: str | None = Field(
        default=None,
        description="Country name if user specified an unsupported market.",
    )
    seniority: str | None = Field(
        default=None,
        description="Updated seniority ONLY if user explicitly provided it.",
    )
    work_mode: WorkMode | None = Field(
        default=None,
        description="Updated work mode ONLY if user explicitly provided it.",
    )
    currency: CurrencyCode | None = Field(
        default=None,
        description="Updated currency if explicitly stated or inferred from new country.",
    )
    user_provided_fields: list[str] = Field(
        default_factory=list,
        description="Names of fields explicitly clarified by the user in this turn.",
    )


class SearchPlanDraft(BaseModel):
    """LLM-generated search planning fields before engineering bounds are applied."""

    canonical_role: str = Field(
        min_length=2,
        description="Normalized canonical job title for search and reporting.",
    )
    relevant_title_variants: list[str] = Field(
        min_length=1,
        max_length=8,
        description="Closely related job title variants to broaden recall accurately.",
    )
    search_assumptions: list[str] = Field(
        default_factory=list,
        description="Transparent assumptions made for search scope and defaults.",
    )


class SearchPlan(BaseModel):
    """Validated search plan controlling downstream job retrieval and filtering."""

    canonical_role: str = Field(min_length=2)
    relevant_title_variants: list[str] = Field(min_length=1, max_length=10)
    location: str = Field(min_length=1)
    country: SupportedCountry
    geographic_scope: GeographicScope = "city"
    seniority: str | None = None
    work_mode: WorkMode | None = None
    date_range_days: int = Field(default=30, ge=1, le=365)
    target_posting_count: int = Field(default=100, ge=1, le=1000)
    minimum_relevant_posting_threshold: int = Field(default=30, ge=1, le=1000)
    max_search_retries: int = Field(default=2, ge=0, le=5)
    currency: CurrencyCode
    search_assumptions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_thresholds(self) -> "SearchPlan":
        if self.minimum_relevant_posting_threshold > self.target_posting_count:
            raise ValueError(
                "minimum_relevant_posting_threshold cannot exceed target_posting_count"
            )
        deduped_variants = [v.strip() for v in self.relevant_title_variants if v.strip()]
        if not deduped_variants:
            raise ValueError("relevant_title_variants must include at least one title")
        self.relevant_title_variants = list(dict.fromkeys(deduped_variants))
        return self


class StartRunRequest(BaseModel):
    """API request to start a new Talent Market Scout graph run."""

    request: str = Field(min_length=3, max_length=2000)
    plan_approval_enabled: bool = Field(
        default=False,
        description="Enable optional second interrupt() to review/edit the generated search plan.",
    )
    role_override: str | None = Field(default=None, max_length=120)
    location_override: str | None = Field(default=None, max_length=120)
    seniority_override: str | None = Field(default=None, max_length=60)
    work_mode_override: WorkMode | None = None
    currency_override: CurrencyCode | None = None
    target_postings: int | None = Field(default=None, ge=10, le=300)
    minimum_postings: int | None = Field(default=None, ge=5, le=200)
    search_date_range_days: int | None = Field(default=None, ge=1, le=90)
    background: bool = Field(
        default=False,
        description="Execute graph asynchronously in a background thread so clients can poll live progress.",
    )


class ResumeRunRequest(BaseModel):
    """API request to resume an interrupted graph run on the same thread."""

    answers: dict[str, str] | None = Field(
        default=None,
        description="Keyed clarification answers mapped by question ID or field name.",
    )
    answer_text: str | None = Field(
        default=None,
        description="Optional single free-text clarification response.",
    )
    approved: bool | None = Field(
        default=None,
        description="Approval decision when resuming from plan approval interrupt.",
    )
    plan_edits: dict[str, Any] | None = Field(
        default=None,
        description="Optional edits to apply to SearchPlan during plan approval.",
    )
    cancel: bool = Field(
        default=False,
        description="Set true to cancel the paused run gracefully.",
    )
    background: bool = Field(
        default=False,
        description="Resume graph asynchronously in a background thread so clients can poll live progress.",
    )


class PendingInterruptPayload(BaseModel):
    """Sanitized representation of the active LangGraph interrupt payload."""

    interrupt_type: Literal["clarification", "plan_approval"]
    message: str
    questions: list[ClarificationQuestion] = Field(default_factory=list)
    search_plan: SearchPlan | None = None
    attempt: int | None = None
    max_attempts: int | None = None


class NodeTimingRecord(BaseModel):
    """Observed wall-clock execution duration for a single LangGraph node invocation."""

    node: str
    duration_ms: float = Field(ge=0.0)


class RunStatusResponse(BaseModel):
    """Current run status returned by start, status, resume, and cancel endpoints."""

    thread_id: str
    execution_status: ExecutionStatus
    pipeline_stage: str
    executed_nodes: list[str] = Field(default_factory=list)
    node_timings: list[NodeTimingRecord] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    elapsed_seconds: float | None = None
    clarification_attempts: int
    max_clarification_attempts: int
    has_search_plan: bool
    has_computed_metrics: bool = False
    has_market_brief: bool = False
    original_request: str | None = None
    parsed_role: str | None = None
    parsed_location: str | None = None
    resolved_role: str | None = None
    resolved_location: str | None = None
    geographic_scope: GeographicScope | None = None
    country: SupportedCountry | None = None
    currency: CurrencyCode | None = None
    search_termination_reason: str | None = None
    completed_with_limitations: bool = False
    pending_interrupt: PendingInterruptPayload | None = None
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error_message: str | None = None


class SearchPlanResponse(BaseModel):
    """Response wrapper for retrieving a run's generated search plan."""

    thread_id: str
    execution_status: ExecutionStatus
    plan_approved: bool
    search_plan: SearchPlan


class SanitizedRunStateResponse(BaseModel):
    """Sanitized inspection view of LangGraph state without secrets or private reasoning."""

    thread_id: str
    execution_status: ExecutionStatus
    pipeline_stage: str
    executed_nodes: list[str] = Field(default_factory=list)
    node_timings: list[NodeTimingRecord] = Field(default_factory=list)
    elapsed_seconds: float | None = None
    original_request: str
    parsed_role: str | None = None
    parsed_location: str | None = None
    resolved_role: str | None = None
    resolved_location: str | None = None
    geographic_scope: GeographicScope | None = None
    country: SupportedCountry | None = None
    seniority: str | None = None
    work_mode: WorkMode | None = None
    currency: CurrencyCode | None = None
    user_provided_fields: list[str] = Field(default_factory=list)
    inferred_defaults: dict[str, str] = Field(default_factory=dict)
    detected_conflicts: list[ConflictRecord] = Field(default_factory=list)
    is_request_clear: bool
    validation_issues: list[str] = Field(default_factory=list)
    clarification_questions: list[ClarificationQuestion] = Field(default_factory=list)
    clarification_history: list[ClarificationTurn] = Field(default_factory=list)
    clarification_attempts: int
    max_clarification_attempts: int
    plan_approval_enabled: bool
    plan_approved: bool
    search_plan: SearchPlan | None = None
    search_retry_count: int
    search_termination_reason: str | None = None
    completed_with_limitations: bool = False
    broadening_history: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls_used: int = 0
    raw_posting_count: int
    unique_posting_count: int = 0
    relevant_posting_count: int
    duplicate_count: int
    rejected_posting_count: int = 0
    unanalyzed_posting_count: int = 0
    rejection_reasons_summary: dict[str, int] = Field(default_factory=dict)
    quota_usage: dict[str, int] = Field(default_factory=dict)
    has_computed_metrics: bool = False
    has_market_brief: bool = False
    tool_execution_metadata: list[dict[str, Any]] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    pending_interrupt: PendingInterruptPayload | None = None
    error_message: str | None = None


class GraphNodeMeta(BaseModel):
    """Node metadata derived from the compiled LangGraph StateGraph."""

    id: str
    label: str
    stage_group: Literal["intake", "clarification", "planning", "retrieval", "analysis", "terminal"]


class GraphEdgeMeta(BaseModel):
    """Edge metadata derived from the compiled LangGraph StateGraph."""

    source: str
    target: str
    label: str | None = None
    conditional: bool = False


class GraphTopologyResponse(BaseModel):
    """Compiled LangGraph topology returned for frontend React Flow rendering."""

    nodes: list[GraphNodeMeta]
    edges: list[GraphEdgeMeta]
    mermaid: str
