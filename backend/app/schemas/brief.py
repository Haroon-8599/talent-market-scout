"""Pydantic schemas for batch analysis, computed market metrics, and validated market briefs."""

from typing import Any, Literal

from pydantic import BaseModel, Field

ConfidenceTag = Literal["High", "Medium", "Low"]
HiringOutlookCategory = Literal["Favourable", "Competitive", "Hard to fill"]
SkillCategory = Literal["technical", "domain", "soft", "responsibility"]
EvidenceSource = Literal["title", "description", "both", "unknown"]
RequirementLevel = Literal["required", "preferred", "mentioned", "unknown"]
SkillCoverageStatus = Literal[
    "skills_extracted",
    "no_explicit_skills_detected",
    "missing_description",
    "insufficient_text",
    "extraction_failed",
]


class SkillMention(BaseModel):
    """Structured skill/competency mention tied to evidence source and category."""

    raw_term: str = Field(min_length=1)
    canonical_name: str | None = None
    category: SkillCategory = "technical"
    requirement_level: RequirementLevel = "mentioned"
    evidence_source: EvidenceSource = "description"


# --- Batch LLM Skill & Context Extraction ---


class PostingSkillExtraction(BaseModel):
    """Structured extraction for a single posting tied to its provider_job_id."""

    provider_job_id: str = Field(min_length=1)
    required_skills: list[str] = Field(
        default_factory=list,
        description="Skills explicitly stated as required or must-have in the job description.",
    )
    preferred_skills: list[str] = Field(
        default_factory=list,
        description="Skills explicitly stated as preferred, nice-to-have, or bonus.",
    )
    general_skills: list[str] = Field(
        default_factory=list,
        description="Skills explicitly mentioned in the description without required/preferred distinction.",
    )
    skill_mentions: list[SkillMention] = Field(
        default_factory=list,
        description="Categorized skill mentions distinguishing technical, domain, soft, and generic responsibilities.",
    )
    role_context_summary: str | None = Field(
        default=None,
        description="Brief one-line factual summary of core responsibilities from the description.",
    )


class PostingBatchAnalysisOutput(BaseModel):
    """Structured output returned by Gemini for one batch of job descriptions."""

    postings: list[PostingSkillExtraction] = Field(default_factory=list)


class BatchExecutionRecord(BaseModel):
    """Audit record for a single sequential analysis batch."""

    batch_id: str = ""
    batch_index: int = Field(ge=1)
    posting_ids: list[str] = Field(default_factory=list)
    estimated_tokens: int = Field(ge=0)
    status: Literal["succeeded", "failed"]
    extracted_count: int = Field(default=0, ge=0)
    error: str | None = None


class AnalysisCoverage(BaseModel):
    """Coverage summary across batch processing."""

    total_relevant_postings: int = Field(ge=0)
    total_batches: int = Field(ge=0)
    succeeded_batches: int = Field(ge=0)
    failed_batches: int = Field(ge=0)
    analyzed_posting_count: int = Field(ge=0)
    unanalyzed_posting_count: int = Field(default=0, ge=0)
    extraction_coverage: float = Field(default=1.0, ge=0.0, le=1.0)
    batch_success_rate: float = Field(ge=0.0, le=1.0)
    batches: list[BatchExecutionRecord] = Field(default_factory=list)


# --- Deterministic Market Metrics ---


class EmployerCount(BaseModel):
    employer: str
    count: int = Field(ge=1)
    share_percent: float = Field(ge=0.0, le=100.0)


class TitleCount(BaseModel):
    title: str
    count: int = Field(ge=1)
    share_percent: float = Field(ge=0.0, le=100.0)


class RecencyCounts(BaseModel):
    last_7_days: int = Field(default=0, ge=0)
    last_14_days: int = Field(default=0, ge=0)
    last_30_days: int = Field(default=0, ge=0)
    older_than_30_days: int = Field(default=0, ge=0)
    unknown_date_count: int = Field(default=0, ge=0)


class DemandMetrics(BaseModel):
    provider_reported_total: int | None = Field(
        default=None,
        description="Total matching postings reported by the external provider search count (not the retrieved sample).",
    )
    retrieved_count: int = Field(ge=0)
    unique_count: int = Field(ge=0)
    relevant_count: int = Field(ge=0)
    analyzed_count: int = Field(ge=0)
    description_coverage_count: int = Field(ge=0)
    description_coverage_rate: float = Field(ge=0.0, le=1.0)
    unique_employers_count: int = Field(ge=0)
    top_hiring_employers: list[EmployerCount] = Field(default_factory=list)
    posting_recency: RecencyCounts
    title_distribution: list[TitleCount] = Field(default_factory=list)


class CompensationMetrics(BaseModel):
    target_currency: str
    normalized_period: Literal["annual"] = "annual"
    disclosed_salary_count: int = Field(
        default=0,
        ge=0,
        description="Total employer-disclosed salary postings regardless of currency conversion eligibility.",
    )
    valid_salary_sample_count: int = Field(ge=0)
    salary_disclosure_rate: float = Field(ge=0.0, le=1.0)
    normalization_coverage: float = Field(default=0.0, ge=0.0, le=1.0)
    median_annual: float | None = None
    p25_annual: float | None = None
    p75_annual: float | None = None
    middle_50_range: tuple[float, float] | None = None
    min_annual: float | None = None
    max_annual: float | None = None
    predicted_salary_excluded_count: int = Field(default=0, ge=0)
    predicted_median_annual: float | None = None
    excluded_incompatible_currency_count: int = Field(default=0, ge=0)
    excluded_unknown_period_count: int = Field(default=0, ge=0)
    unknown_provenance_excluded_count: int = Field(default=0, ge=0)
    invalid_salary_excluded_count: int = Field(default=0, ge=0)
    missing_salary_count: int = Field(default=0, ge=0)
    wide_range_warning: bool = False
    limited_sample_label: str | None = None
    salary_recommendation_available: bool = False
    conversion_assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class SkillStat(BaseModel):
    skill_name: str
    category: SkillCategory = "technical"
    frequency: int = Field(ge=1)
    percentage: float = Field(ge=0.0, le=100.0)
    supporting_posting_ids: list[str] = Field(default_factory=list)
    required_count: int = Field(default=0, ge=0)
    preferred_count: int = Field(default=0, ge=0)
    mentioned_count: int = Field(default=0, ge=0)
    description_evidence_count: int = Field(default=0, ge=0)
    title_only_count: int = Field(default=0, ge=0)
    confidence: ConfidenceTag
    prevalence_uncertainty_note: str | None = None


class SkillsMetrics(BaseModel):
    total_postings_evaluated: int = Field(ge=0)
    postings_with_descriptions_analyzed: int = Field(ge=0)
    unique_skills_count: int = Field(ge=0)
    filtered_generic_terms_count: int = Field(default=0, ge=0)
    coverage_breakdown: dict[str, int] = Field(default_factory=dict)
    top_skills: list[SkillStat] = Field(default_factory=list)
    soft_skills: list[SkillStat] = Field(default_factory=list)


class ConfidenceAssessment(BaseModel):
    demand_confidence: ConfidenceTag
    compensation_confidence: ConfidenceTag
    skills_confidence: ConfidenceTag
    hiring_outlook_confidence: ConfidenceTag = "Low"
    overall_confidence: ConfidenceTag
    methodology_notes: list[str] = Field(default_factory=list)


class HiringOutlookAssessment(BaseModel):
    category: HiringOutlookCategory
    is_provisional: bool = False
    reason_summary: str
    uncertainty_note: str
    signals: dict[str, Any] = Field(default_factory=dict)


class ComputedMarketMetrics(BaseModel):
    """Complete deterministic metrics payload computed from postings and extracted skills."""

    demand: DemandMetrics
    compensation: CompensationMetrics
    skills: SkillsMetrics
    confidence: ConfidenceAssessment
    hiring_outlook: HiringOutlookAssessment
    analysis_coverage: AnalysisCoverage


# --- Structured Market Brief (Pydantic Output + Validation) ---


class BriefInsightDraft(BaseModel):
    """LLM-authored narrative insight grounded in a metric category and posting IDs."""

    category: Literal["demand", "compensation", "skills", "employer", "recency"]
    subject_skill: str | None = Field(
        default=None,
        description="Canonical skill name when category='skills' (e.g. 'ETL', 'SQL', 'PostgreSQL').",
    )
    finding: str = Field(min_length=10)
    supporting_posting_ids: list[str] = Field(default_factory=list)
    caveat: str = Field(min_length=5)


class MarketBriefNarrativeDraft(BaseModel):
    """LLM structured output draft before deterministic validation and metric binding."""

    summary: str = Field(
        min_length=20,
        description="Two to three concise sentences summarizing evidence-backed market findings.",
    )
    insights: list[BriefInsightDraft] = Field(min_length=2, max_length=6)
    suggested_job_title: str = Field(min_length=2)
    salary_band_guidance: str = Field(min_length=5)
    top_skills_to_lead: list[str] = Field(default_factory=list, max_length=8)
    outlook_one_line_reason: str = Field(min_length=5)
    outlook_uncertainty: str = Field(min_length=5)


class BriefInsight(BaseModel):
    category: Literal["demand", "compensation", "skills", "employer", "recency"] = "demand"
    finding: str
    confidence: ConfidenceTag
    evidence_count: int = Field(ge=0)
    denominator_count: int = Field(default=0, ge=0)
    example_posting_ids: list[str] = Field(default_factory=list)
    supporting_posting_ids: list[str] = Field(default_factory=list)
    caveat: str


class BriefRecommendations(BaseModel):
    suggested_job_title: str
    salary_band: str
    top_skills_to_lead: list[str] = Field(default_factory=list)


class BriefHiringOutlook(BaseModel):
    category: HiringOutlookCategory
    one_line_reason: str
    uncertainty: str
    is_provisional: bool = False


class BriefRunNotes(BaseModel):
    original_request: str
    questions_asked: list[str] = Field(default_factory=list)
    answers_given: list[dict[str, str]] = Field(default_factory=list)
    search_queries: list[dict[str, Any]] = Field(default_factory=list)
    search_retries: int = Field(ge=0)
    search_termination_reason: str | None = None
    postings_analysed: int = Field(ge=0)
    salary_sample_count: int = Field(ge=0)
    assumptions: list[str] = Field(default_factory=list)
    api_errors: list[str] = Field(default_factory=list)
    data_limitations: list[str] = Field(default_factory=list)


class EvidenceRecord(BaseModel):
    posting_id: str
    title: str
    employer: str | None = None
    location: str | None = None
    country: str | None = None
    source_url: str | None = None
    posting_date: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    salary_period: str | None = None
    salary_prediction_status: str | None = None
    employment_type: str | None = None
    source_provider: str | None = None
    extracted_skills: list[str] = Field(default_factory=list)
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    skill_coverage_status: SkillCoverageStatus = "skills_extracted"
    truncation_suspected: bool = False
    relevance_attributes: dict[str, str] = Field(default_factory=dict)


class MarketBrief(BaseModel):
    """Validated final recruitment intelligence brief with 6 required sections."""

    summary: str
    insights: list[BriefInsight] = Field(min_length=1)
    recommendations: BriefRecommendations
    hiring_outlook: BriefHiringOutlook
    run_notes: BriefRunNotes
    evidence_registry: list[EvidenceRecord] = Field(default_factory=list)


# --- Backend API Response Schemas ---


class ComputedMetricsResponse(BaseModel):
    thread_id: str
    execution_status: str
    computed_market_metrics: ComputedMarketMetrics


class MarketBriefResponse(BaseModel):
    thread_id: str
    execution_status: str
    market_brief: MarketBrief
    markdown: str


class EvidenceRegistryResponse(BaseModel):
    thread_id: str
    total_records: int
    records: list[EvidenceRecord]
