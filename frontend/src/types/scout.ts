export type ExecutionStatus =
  | "running"
  | "awaiting_clarification"
  | "awaiting_plan_approval"
  | "completed"
  | "failed"
  | "cancelled";

export type SupportedCountry = "us" | "in";
export type WorkMode = "onsite" | "hybrid" | "remote";
export type CurrencyCode = "USD" | "INR";
export type GeographicScope = "city" | "state" | "country";
export type ProviderConnectivityStatus = "unknown" | "verified" | "error";
export type ConfidenceTag = "High" | "Medium" | "Low";
export type HiringOutlookCategory = "Favourable" | "Competitive" | "Hard to fill";

export interface ConflictRecord {
  field: "role" | "location" | "seniority" | "work_mode" | "currency";
  request_value: string;
  filter_value: string;
  description: string;
  options: string[];
}

export interface HealthResponse {
  status: "ok";
  app_name: string;
  version: string;
  environment: string;
  llm_model: string;
  llm_configured: boolean;
  adzuna_configured: boolean;
  llm_connectivity?: ProviderConnectivityStatus;
  adzuna_connectivity?: ProviderConnectivityStatus;
  supported_markets: string[];
  timestamp: string;
}

export interface ClarificationQuestion {
  id: string;
  question: string;
  reason: string;
  suggested_options: string[];
  conflict_field?: string | null;
  request_value?: string | null;
  filter_value?: string | null;
}

export interface ClarificationTurn {
  attempt: number;
  questions: ClarificationQuestion[];
  answers: Record<string, string>;
  resolved_fields: string[];
}

export interface SearchPlan {
  canonical_role: string;
  relevant_title_variants: string[];
  location: string;
  country: SupportedCountry;
  geographic_scope?: GeographicScope;
  seniority: string | null;
  work_mode: WorkMode | null;
  date_range_days: number;
  target_posting_count: number;
  minimum_relevant_posting_threshold: number;
  max_search_retries: number;
  currency: CurrencyCode;
  search_assumptions: string[];
}

export interface PendingInterruptPayload {
  interrupt_type: "clarification" | "plan_approval";
  message: string;
  questions: ClarificationQuestion[];
  search_plan: SearchPlan | null;
  attempt: number | null;
  max_attempts: number | null;
}

export interface StartRunRequest {
  request: string;
  plan_approval_enabled?: boolean;
  role_override?: string | null;
  location_override?: string | null;
  seniority_override?: string | null;
  work_mode_override?: WorkMode | null;
  currency_override?: CurrencyCode | null;
  target_postings?: number | null;
  minimum_postings?: number | null;
  search_date_range_days?: number | null;
  background?: boolean;
}

export interface ResumeRunRequest {
  answers?: Record<string, string>;
  answer_text?: string;
  approved?: boolean;
  plan_edits?: Partial<SearchPlan>;
  cancel?: boolean;
  background?: boolean;
}

export interface NodeTimingRecord {
  node: string;
  duration_ms: number;
}

export interface RunStatusResponse {
  thread_id: string;
  execution_status: ExecutionStatus;
  pipeline_stage: string;
  executed_nodes: string[];
  node_timings: NodeTimingRecord[];
  created_at: string;
  updated_at: string;
  elapsed_seconds: number | null;
  clarification_attempts: number;
  max_clarification_attempts: number;
  has_search_plan: boolean;
  has_computed_metrics: boolean;
  has_market_brief: boolean;
  original_request: string | null;
  parsed_role: string | null;
  parsed_location: string | null;
  resolved_role?: string | null;
  resolved_location?: string | null;
  geographic_scope?: GeographicScope | null;
  country: SupportedCountry | null;
  currency: CurrencyCode | null;
  search_termination_reason: string | null;
  completed_with_limitations?: boolean;
  pending_interrupt: PendingInterruptPayload | null;
  assumptions: string[];
  warnings: string[];
  error_message: string | null;
}

export interface SanitizedRunStateResponse {
  thread_id: string;
  execution_status: ExecutionStatus;
  pipeline_stage: string;
  executed_nodes: string[];
  node_timings: NodeTimingRecord[];
  elapsed_seconds: number | null;
  original_request: string;
  parsed_role: string | null;
  parsed_location: string | null;
  resolved_role?: string | null;
  resolved_location?: string | null;
  geographic_scope?: GeographicScope | null;
  country: SupportedCountry | null;
  seniority: string | null;
  work_mode: WorkMode | null;
  currency: CurrencyCode | null;
  user_provided_fields: string[];
  inferred_defaults: Record<string, string>;
  detected_conflicts?: ConflictRecord[];
  is_request_clear: boolean;
  validation_issues: string[];
  clarification_questions: ClarificationQuestion[];
  clarification_history: ClarificationTurn[];
  clarification_attempts: number;
  max_clarification_attempts: number;
  plan_approval_enabled: boolean;
  plan_approved: boolean;
  search_plan: SearchPlan | null;
  search_retry_count: number;
  search_termination_reason: string | null;
  completed_with_limitations?: boolean;
  broadening_history?: Array<Record<string, unknown>>;
  tool_calls_used: number;
  raw_posting_count: number;
  unique_posting_count: number;
  relevant_posting_count: number;
  duplicate_count: number;
  rejected_posting_count: number;
  unanalyzed_posting_count?: number;
  rejection_reasons_summary: Record<string, number>;
  quota_usage: Record<string, number>;
  has_computed_metrics: boolean;
  has_market_brief: boolean;
  tool_execution_metadata: Array<Record<string, unknown>>;
  assumptions: string[];
  warnings: string[];
  pending_interrupt: PendingInterruptPayload | null;
  error_message: string | null;
}

export interface BatchExecutionRecord {
  batch_id?: string;
  batch_index: number;
  posting_ids: string[];
  estimated_tokens: number;
  status: "succeeded" | "failed";
  extracted_count: number;
  error: string | null;
}

export interface AnalysisCoverage {
  total_relevant_postings: number;
  total_batches: number;
  succeeded_batches: number;
  failed_batches: number;
  analyzed_posting_count: number;
  unanalyzed_posting_count?: number;
  extraction_coverage?: number;
  batch_success_rate: number;
  batches: BatchExecutionRecord[];
}

export interface EmployerCount {
  employer: string;
  count: number;
  share_percent: number;
}

export interface TitleCount {
  title: string;
  count: number;
  share_percent: number;
}

export interface RecencyCounts {
  last_7_days: number;
  last_14_days: number;
  last_30_days: number;
  older_than_30_days: number;
  unknown_date_count: number;
}

export interface DemandMetrics {
  provider_reported_total: number | null;
  retrieved_count: number;
  unique_count: number;
  relevant_count: number;
  analyzed_count: number;
  description_coverage_count: number;
  description_coverage_rate: number;
  unique_employers_count: number;
  top_hiring_employers: EmployerCount[];
  posting_recency: RecencyCounts;
  title_distribution: TitleCount[];
}

export interface CompensationMetrics {
  target_currency: string;
  normalized_period: "annual";
  disclosed_salary_count: number;
  valid_salary_sample_count: number;
  salary_disclosure_rate: number;
  normalization_coverage?: number;
  median_annual: number | null;
  p25_annual: number | null;
  p75_annual: number | null;
  middle_50_range: [number, number] | null;
  min_annual: number | null;
  max_annual: number | null;
  predicted_salary_excluded_count: number;
  predicted_median_annual: number | null;
  excluded_incompatible_currency_count: number;
  excluded_unknown_period_count: number;
  unknown_provenance_excluded_count?: number;
  invalid_salary_excluded_count?: number;
  missing_salary_count: number;
  wide_range_warning: boolean;
  limited_sample_label?: string | null;
  salary_recommendation_available: boolean;
  conversion_assumptions: string[];
  limitations: string[];
}

export type SkillCategory = "technical" | "domain" | "soft" | "responsibility";
export type SkillCoverageStatus =
  | "skills_extracted"
  | "no_explicit_skills_detected"
  | "missing_description"
  | "insufficient_text"
  | "extraction_failed";

export interface SkillStat {
  skill_name: string;
  category?: SkillCategory;
  frequency: number;
  percentage: number;
  supporting_posting_ids: string[];
  required_count: number;
  preferred_count: number;
  mentioned_count?: number;
  description_evidence_count?: number;
  title_only_count?: number;
  confidence: ConfidenceTag;
  prevalence_uncertainty_note?: string | null;
}

export interface SkillsMetrics {
  total_postings_evaluated: number;
  postings_with_descriptions_analyzed: number;
  unique_skills_count: number;
  filtered_generic_terms_count?: number;
  coverage_breakdown?: Record<string, number>;
  top_skills: SkillStat[];
  soft_skills?: SkillStat[];
}

export interface ConfidenceAssessment {
  demand_confidence: ConfidenceTag;
  compensation_confidence: ConfidenceTag;
  skills_confidence: ConfidenceTag;
  hiring_outlook_confidence?: ConfidenceTag;
  overall_confidence: ConfidenceTag;
  methodology_notes: string[];
}

export interface HiringOutlookAssessment {
  category: HiringOutlookCategory;
  is_provisional: boolean;
  reason_summary: string;
  uncertainty_note: string;
  signals: Record<string, unknown>;
}

export interface ComputedMarketMetrics {
  demand: DemandMetrics;
  compensation: CompensationMetrics;
  skills: SkillsMetrics;
  confidence: ConfidenceAssessment;
  hiring_outlook: HiringOutlookAssessment;
  analysis_coverage: AnalysisCoverage;
}

export interface BriefInsight {
  category: "demand" | "compensation" | "skills" | "employer" | "recency";
  finding: string;
  confidence: ConfidenceTag;
  evidence_count: number;
  denominator_count: number;
  example_posting_ids: string[];
  supporting_posting_ids: string[];
  caveat: string;
}

export interface BriefRecommendations {
  suggested_job_title: string;
  salary_band: string;
  top_skills_to_lead: string[];
}

export interface BriefHiringOutlook {
  category: HiringOutlookCategory;
  one_line_reason: string;
  uncertainty: string;
  is_provisional: boolean;
}

export interface BriefRunNotes {
  original_request: string;
  questions_asked: string[];
  answers_given: Array<Record<string, string>>;
  search_queries: Array<Record<string, unknown>>;
  search_retries: number;
  search_termination_reason: string | null;
  postings_analysed: number;
  salary_sample_count: number;
  assumptions: string[];
  api_errors: string[];
  data_limitations: string[];
}

export interface EvidenceRecord {
  posting_id: string;
  title: string;
  employer: string | null;
  location: string | null;
  country: string | null;
  source_url: string | null;
  posting_date: string | null;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string | null;
  salary_period: string | null;
  salary_prediction_status: string | null;
  employment_type: string | null;
  source_provider: string | null;
  extracted_skills: string[];
  required_skills: string[];
  preferred_skills: string[];
  skill_coverage_status?: SkillCoverageStatus;
  truncation_suspected?: boolean;
  relevance_attributes: Record<string, string>;
}

export interface MarketBrief {
  summary: string;
  insights: BriefInsight[];
  recommendations: BriefRecommendations;
  hiring_outlook: BriefHiringOutlook;
  run_notes: BriefRunNotes;
  evidence_registry: EvidenceRecord[];
}

export interface ComputedMetricsResponse {
  thread_id: string;
  execution_status: ExecutionStatus;
  computed_market_metrics: ComputedMarketMetrics;
}

export interface MarketBriefResponse {
  thread_id: string;
  execution_status: ExecutionStatus;
  market_brief: MarketBrief;
  markdown: string;
}

export interface EvidenceRegistryResponse {
  thread_id: string;
  total_records: number;
  records: EvidenceRecord[];
}

export interface GraphNodeMeta {
  id: string;
  label: string;
  stage_group: "intake" | "clarification" | "planning" | "retrieval" | "analysis" | "terminal";
}

export interface GraphEdgeMeta {
  source: string;
  target: string;
  label: string | null;
  conditional: boolean;
}

export interface GraphTopologyResponse {
  nodes: GraphNodeMeta[];
  edges: GraphEdgeMeta[];
  mermaid: string;
}

export interface ResearchSettings {
  preferredCurrency: "" | CurrencyCode;
  searchDateRangeDays: number;
  targetPostings: number;
  minimumPostings: number;
  planApprovalDefault: boolean;
}
