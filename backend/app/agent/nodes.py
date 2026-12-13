"""LangGraph workflow node implementations and conditional routers.

Phase 2 implements intake, validation, bounded human-in-the-loop clarification,
answer merging, search plan generation, optional plan approval, and plan validation.
Downstream retrieval, batch analysis, metric calculation, and brief generation nodes
(Phases 3-6) are wired into the graph topology as deferred pass-through nodes that
explicitly preserve empty retrieval/brief outputs without fabricating results.
"""

from collections.abc import Callable
import json
import logging
import re
from typing import Any, Literal

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.types import interrupt
from pydantic import BaseModel, ValidationError

from app.agent.state import MarketScoutState
from app.core.config import Settings
from app.core.logging import redact_text
from app.prompts.analysis_and_brief import BATCH_EXTRACTION_SYSTEM_PROMPT
from app.prompts.intake_and_planning import (
    CLARIFICATION_MERGE_SYSTEM_PROMPT,
    INTAKE_SYSTEM_PROMPT,
    SEARCH_AGENT_SYSTEM_PROMPT,
    SEARCH_PLAN_SYSTEM_PROMPT,
)
from app.schemas.agent import (
    ClarificationMergeOutput,
    ClarificationQuestion,
    ClarificationTurn,
    ConflictRecord,
    CurrencyCode,
    GeographicScope,
    HiringRequest,
    SearchPlan,
    SearchPlanDraft,
    SupportedCountry,
    WorkMode,
)
from app.schemas.brief import (
    AnalysisCoverage,
    BatchExecutionRecord,
    ComputedMarketMetrics,
    MarketBrief,
    PostingBatchAnalysisOutput,
    PostingSkillExtraction,
)
from app.schemas.jobs import JobPosting, ProviderSearchResult
from app.services.brief_synthesis import render_brief_markdown, synthesize_market_brief
from app.services.jobs_provider import (
    JobsProvider,
    JobsProviderError,
    ProviderAuthError,
    QuotaExceededError,
    QuotaTracker,
)
from app.services.market_analytics import (
    compute_market_metrics,
    create_analysis_batches,
    estimate_posting_tokens,
)
from app.services.posting_processing import (
    deduplicate_postings,
    filter_relevant_postings as run_relevance_filter,
)
from app.tools.job_search import (
    ToolArgumentValidationError,
    canonical_query_key,
    create_search_jobs_tool,
    validate_tool_args_against_plan,
)

logger = logging.getLogger(__name__)

# Single-word or generic titles that require specialization clarification.
_GENERIC_ROLE_WORDS = {
    "analyst",
    "architect",
    "associate",
    "consultant",
    "coordinator",
    "designer",
    "developer",
    "director",
    "engineer",
    "intern",
    "lead",
    "manager",
    "programmer",
    "scientist",
    "specialist",
    "technician",
}

_MODIFIER_WORDS = {
    "associate",
    "experienced",
    "hybrid",
    "jr",
    "junior",
    "lead",
    "mid",
    "mid-level",
    "onsite",
    "on-site",
    "principal",
    "remote",
    "senior",
    "sr",
    "staff",
}

_VAGUE_PHRASES = {
    "any",
    "anything",
    "any role",
    "any tech role",
    "not sure",
    "unsure",
    "whatever",
    "you decide",
    "no preference",
    "general",
    "tech",
}

_US_CITIES_AND_STATES = (
    "san francisco",
    "new york",
    "texas",
    "austin",
    "california",
    "seattle",
    "boston",
    "chicago",
    "atlanta",
    "denver",
    "florida",
    "washington",
    "dallas",
    "houston",
    "san jose",
    "los angeles",
    "nyc",
    "tx",
    "ca",
)

_US_COUNTRY_NAMES = (
    "united states of america",
    "united states",
    "usa",
    "u.s.",
    "america",
    "us",
)

_IN_CITIES_AND_STATES = (
    "bangalore",
    "bengaluru",
    "mumbai",
    "hyderabad",
    "new delhi",
    "delhi",
    "ncr",
    "gurgaon",
    "gurugram",
    "noida",
    "pune",
    "chennai",
    "kolkata",
    "karnataka",
    "maharashtra",
    "telangana",
    "tamil nadu",
)

_IN_COUNTRY_NAMES = ("india",)

_COUNTRY_WIDE_SET = {"india", "in", "united states", "united states of america", "us", "usa", "u.s."}

_STATE_SCOPE_SET = {
    "texas",
    "tx",
    "california",
    "ca",
    "new york",
    "ny",
    "florida",
    "washington",
    "illinois",
    "massachusetts",
    "georgia",
    "colorado",
    "virginia",
    "north carolina",
    "karnataka",
    "maharashtra",
    "telangana",
    "tamil nadu",
}

_EQUIVALENT_GEO_TOKENS: dict[str, str] = {
    "bangalore": "bangalore",
    "bengaluru": "bangalore",
    "mumbai": "mumbai",
    "bombay": "mumbai",
    "gurgaon": "gurgaon",
    "gurugram": "gurgaon",
    "texas": "texas",
    "tx": "texas",
    "united states": "united states",
    "united states of america": "united states",
    "usa": "united states",
    "u.s.": "united states",
    "us": "united states",
    "india": "india",
    "in": "india",
}

_CANONICAL_CITY_DISPLAY: dict[str, str] = {
    "bangalore": "Bangalore",
    "bengaluru": "Bengaluru",
    "mumbai": "Mumbai",
    "hyderabad": "Hyderabad",
    "delhi": "Delhi",
    "new delhi": "New Delhi",
    "gurgaon": "Gurgaon",
    "gurugram": "Gurugram",
    "noida": "Noida",
    "pune": "Pune",
    "chennai": "Chennai",
    "kolkata": "Kolkata",
    "texas": "Texas",
    "austin": "Austin",
    "california": "California",
    "san francisco": "San Francisco",
    "new york": "New York",
    "nyc": "NYC",
    "seattle": "Seattle",
    "boston": "Boston",
    "chicago": "Chicago",
    "atlanta": "Atlanta",
    "denver": "Denver",
    "dallas": "Dallas",
    "houston": "Houston",
    "united states": "United States",
    "india": "India",
}


def _invoke_structured(
    llm: Any,
    schema: type[BaseModel],
    system_prompt: str,
    user_prompt: str,
    *,
    max_retries: int = 2,
) -> BaseModel:
    """Invoke a chat model with structured output and bounded retry on malformed output."""
    structured_llm = llm.with_structured_output(schema)
    max_attempts = max(1, max_retries + 1)
    last_error: Exception | None = None
    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    for attempt in range(1, max_attempts + 1):
        try:
            result = structured_llm.invoke(messages)
            if result is None:
                raise ValueError(f"Model returned None for schema {schema.__name__}.")
            if isinstance(result, schema):
                return result
            if isinstance(result, BaseModel):
                return schema.model_validate(result.model_dump())
            return schema.model_validate(result)
        except (ValidationError, ValueError, TypeError) as exc:
            last_error = exc
            if attempt >= max_attempts:
                break
            messages = [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": (
                        f"{user_prompt}\n\n"
                        f"Previous response failed schema validation ({exc}). "
                        "Return strictly valid structured output matching the schema."
                    ),
                },
            ]

    assert last_error is not None
    raise last_error


def _contains_geo_term(text_lower: str, term: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text_lower) is not None


def _infer_country_from_location(location: str | None) -> SupportedCountry | None:
    if not location:
        return None
    normalized = location.strip().lower()
    if not normalized:
        return None
    if normalized == "in":
        return "in"
    for term in (*_IN_CITIES_AND_STATES, *_IN_COUNTRY_NAMES):
        if _contains_geo_term(normalized, term):
            return "in"
    for term in (*_US_CITIES_AND_STATES, *_US_COUNTRY_NAMES):
        if _contains_geo_term(normalized, term):
            return "us"
    return None


def _extract_explicit_location_from_text(text: str | None) -> str | None:
    """Extract specific city/state (preferred) or country name explicitly present in text."""
    if not text or not text.strip():
        return None
    lower = text.strip().lower()
    # Check specific cities/states before broad country names so Bangalore/Texas never collapse to India/US.
    for term in (*_IN_CITIES_AND_STATES, *_US_CITIES_AND_STATES):
        if len(term) <= 2:
            continue
        if _contains_geo_term(lower, term):
            return _CANONICAL_CITY_DISPLAY.get(term, term.title())
    for term in (*_IN_COUNTRY_NAMES, *_US_COUNTRY_NAMES):
        if term == "us":
            continue
        if _contains_geo_term(lower, term):
            return _CANONICAL_CITY_DISPLAY.get(term, term.title())
    return None


def _clean_location_label(location: str | None) -> str | None:
    if not location or not location.strip():
        return None
    cleaned = re.sub(r"^(?:in|at|near)\s+", "", location.strip(), flags=re.IGNORECASE).strip(" ,.")
    return cleaned or None


def _default_currency_for_country(country: SupportedCountry | None) -> CurrencyCode | None:
    if country == "us":
        return "USD"
    if country == "in":
        return "INR"
    return None


def _infer_geographic_scope(location: str | None) -> GeographicScope:
    if not location or not location.strip():
        return "country"
    norm = location.strip().lower()
    if norm in _COUNTRY_WIDE_SET:
        return "country"
    if norm in _STATE_SCOPE_SET:
        return "state"
    return "city"


def _canonical_geo_key(location: str | None) -> str:
    if not location:
        return ""
    cleaned = re.sub(r"[^a-z0-9.\s]", " ", location.strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return _EQUIVALENT_GEO_TOKENS.get(cleaned, cleaned)


def _format_location_display(location: str | None, country: SupportedCountry | None) -> str:
    if not location:
        return "United States" if country == "us" else ("India" if country == "in" else "Unspecified")
    norm = location.strip().lower()
    if norm in {"usa", "us", "u.s.", "united states", "united states of america"}:
        return "USA"
    if norm in {"india", "in"}:
        return "India"
    if country == "in" and "india" not in norm:
        return f"{location}, India"
    if country == "us" and "united states" not in norm and "usa" not in norm:
        return f"{location}, USA"
    return location


def _role_core_tokens(role: str | None) -> set[str]:
    if not role:
        return set()
    tokens = re.findall(r"[a-z0-9+#]{2,}", role.lower())
    return {t for t in tokens if t not in _MODIFIER_WORDS and t not in {"in", "at", "for", "of", "the", "and"}}


def _seniority_bucket_value(text: str | None) -> str | None:
    if not text:
        return None
    lower = text.strip().lower()
    if re.search(r"\b(intern|internship|trainee)\b", lower):
        return "intern"
    if re.search(r"\b(junior|jr\.?|entry[- ]level|fresher)\b", lower):
        return "junior"
    if re.search(r"\b(staff|principal|distinguished)\b", lower):
        return "staff"
    if re.search(r"\b(senior|sr\.?|lead)\b", lower):
        return "senior"
    if re.search(r"\b(mid[- ]level|mid|intermediate)\b", lower):
        return "mid"
    return lower


def _reconcile_request_and_overrides(
    *,
    extracted: HiringRequest,
    original_request: str,
    overrides: dict[str, Any],
) -> tuple[
    str | None,
    str | None,
    SupportedCountry | None,
    str | None,
    WorkMode | None,
    CurrencyCode | None,
    list[str],
    dict[str, str],
    list[ConflictRecord],
    list[str],
]:
    """Deterministically reconcile natural-language extraction against explicit filters."""
    assumptions: list[str] = []
    conflicts: list[ConflictRecord] = []
    inferred_defaults = dict(extracted.inferred_defaults)
    user_fields = list(dict.fromkeys(extracted.user_provided_fields))

    # 1. Role reconciliation
    req_role = (extracted.role or "").strip() or None
    ovr_role = (str(overrides["role_override"]).strip() if overrides.get("role_override") else None) or None
    if req_role and ovr_role:
        req_core = _role_core_tokens(req_role)
        ovr_core = _role_core_tokens(ovr_role)
        if req_role.lower() == ovr_role.lower():
            role_val: str | None = req_role
        elif req_core and ovr_core and (req_core == ovr_core or req_core.issubset(ovr_core) or ovr_core.issubset(req_core)):
            role_val = ovr_role if len(ovr_core) >= len(req_core) else req_role
            assumptions.append(
                f"Combined compatible role refinement '{role_val}' from prompt '{req_role}' and filter '{ovr_role}'."
            )
        else:
            role_val = req_role
            conflicts.append(
                ConflictRecord(
                    field="role",
                    request_value=req_role,
                    filter_value=ovr_role,
                    description=(
                        f"Your hiring request specifies role '{req_role}', while the optional role filter specifies '{ovr_role}'."
                    ),
                    options=[req_role, ovr_role, "Specify another role"],
                )
            )
        if "role" not in user_fields:
            user_fields.append("role")
    else:
        role_val = ovr_role or req_role
        if ovr_role and "role" not in user_fields:
            user_fields.append("role")

    # 2. Location & country reconciliation
    llm_loc = _clean_location_label(extracted.location)
    explicit_loc = _extract_explicit_location_from_text(original_request)
    if not llm_loc or (
        llm_loc.lower() in _COUNTRY_WIDE_SET
        and explicit_loc is not None
        and explicit_loc.lower() not in _COUNTRY_WIDE_SET
    ):
        req_loc = explicit_loc or llm_loc
    else:
        req_loc = llm_loc
    req_country: SupportedCountry | None = _infer_country_from_location(req_loc) or extracted.country

    ovr_loc = _clean_location_label(str(overrides["location_override"])) if overrides.get("location_override") else None
    ovr_country: SupportedCountry | None = _infer_country_from_location(ovr_loc)

    if req_loc and ovr_loc:
        req_key = _canonical_geo_key(req_loc)
        ovr_key = _canonical_geo_key(ovr_loc)
        req_scope = _infer_geographic_scope(req_loc)
        ovr_scope = _infer_geographic_scope(ovr_loc)

        if req_key == ovr_key:
            loc_val = req_loc
            country = req_country or ovr_country
        elif req_country and ovr_country and req_country == ovr_country and (req_scope == "country" or ovr_scope == "country"):
            # Compatible refinement: city/state + matching parent country -> keep narrower city/state.
            if ovr_scope != "country":
                loc_val = ovr_loc
                broader = req_loc
            else:
                loc_val = req_loc
                broader = ovr_loc
            country = req_country
            assumptions.append(
                f"Preserved specific location '{loc_val}' within compatible market filter '{broader}'."
            )
        else:
            # Material geographic conflict (e.g., Mumbai vs USA or Bangalore vs Mumbai)
            loc_val = req_loc
            country = req_country
            req_disp = _format_location_display(req_loc, req_country)
            ovr_disp = _format_location_display(ovr_loc, ovr_country)
            conflicts.append(
                ConflictRecord(
                    field="location",
                    request_value=req_disp,
                    filter_value=ovr_disp,
                    description=(
                        f"Your hiring request specifies {req_disp}, while your selected location filter specifies {ovr_disp}."
                    ),
                    options=[req_disp, ovr_disp, "Specify another location"],
                )
            )
        if "location" not in user_fields:
            user_fields.append("location")
    elif ovr_loc:
        loc_val = ovr_loc
        country = ovr_country or req_country
        if "location" not in user_fields:
            user_fields.append("location")
    else:
        loc_val = req_loc
        country = req_country

    # 3. Seniority reconciliation
    req_sen = (extracted.seniority or "").strip() or None
    ovr_sen = (str(overrides["seniority_override"]).strip() if overrides.get("seniority_override") else None) or None
    if req_sen and ovr_sen:
        req_b = _seniority_bucket_value(req_sen)
        ovr_b = _seniority_bucket_value(ovr_sen)
        if req_b == ovr_b or (req_b in {"senior", "staff"} and ovr_b in {"senior", "staff"}):
            seniority_val: str | None = ovr_sen
        else:
            seniority_val = req_sen
            conflicts.append(
                ConflictRecord(
                    field="seniority",
                    request_value=req_sen,
                    filter_value=ovr_sen,
                    description=(
                        f"Your hiring request implies '{req_sen}' seniority, while your selected seniority filter specifies '{ovr_sen}'."
                    ),
                    options=[req_sen, ovr_sen, "All levels"],
                )
            )
        if "seniority" not in user_fields:
            user_fields.append("seniority")
    else:
        seniority_val = ovr_sen or req_sen
        if ovr_sen and "seniority" not in user_fields:
            user_fields.append("seniority")

    # 4. Work mode reconciliation
    req_wm = extracted.work_mode
    ovr_wm: WorkMode | None = overrides.get("work_mode_override") or None
    if req_wm and ovr_wm and req_wm != ovr_wm:
        work_mode_val: WorkMode | None = req_wm
        conflicts.append(
            ConflictRecord(
                field="work_mode",
                request_value=req_wm,
                filter_value=ovr_wm,
                description=(
                    f"Your hiring request specifies '{req_wm}' work mode, while your selected filter specifies '{ovr_wm}'."
                ),
                options=[req_wm, ovr_wm, "Any work mode"],
            )
        )
    else:
        work_mode_val = ovr_wm or req_wm
    if ovr_wm and "work_mode" not in user_fields:
        user_fields.append("work_mode")

    # 5. Currency reconciliation
    explicit_currency_override: CurrencyCode | None = overrides.get("currency_override") or None
    if explicit_currency_override and "currency" in extracted.user_provided_fields and extracted.currency and extracted.currency != explicit_currency_override:
        currency: CurrencyCode | None = extracted.currency
        conflicts.append(
            ConflictRecord(
                field="currency",
                request_value=extracted.currency,
                filter_value=explicit_currency_override,
                description=(
                    f"Your hiring request specifies currency '{extracted.currency}', while the filter selects '{explicit_currency_override}'."
                ),
                options=[extracted.currency, explicit_currency_override],
            )
        )
    elif explicit_currency_override:
        currency = explicit_currency_override
        if "currency" not in user_fields:
            user_fields.append("currency")
        if country is None:
            country = "us" if currency == "USD" else "in"
            inferred_defaults.setdefault("country", country)
    elif country is not None:
        expected_market_currency = _default_currency_for_country(country)
        if "currency" in extracted.user_provided_fields and extracted.currency is not None:
            currency = extracted.currency
        else:
            currency = expected_market_currency
            if currency:
                inferred_defaults["currency"] = currency
                assumptions.append(
                    f"Inferred compensation currency {currency} from market '{country}'."
                )
    else:
        currency = extracted.currency

    if country and "country" not in user_fields:
        inferred_defaults["country"] = country

    return (
        role_val,
        loc_val,
        country,
        seniority_val,
        work_mode_val,
        currency,
        user_fields,
        inferred_defaults,
        conflicts,
        assumptions,
    )


def _is_role_ambiguous(role: str | None) -> bool:
    if not role or not role.strip():
        return True
    cleaned = re.sub(r"[^a-zA-Z0-9+#/.\-\s]", " ", role).strip().lower()
    if not cleaned or cleaned in _VAGUE_PHRASES:
        return True
    tokens = [tok for tok in cleaned.split() if tok not in _MODIFIER_WORDS]
    if not tokens:
        return True
    if len(tokens) == 1 and (tokens[0] in _GENERIC_ROLE_WORDS or len(tokens[0]) < 3):
        return True
    return False


def _normalize_clarification_answers(raw_response: Any, questions: list[ClarificationQuestion]) -> dict[str, str]:
    """Normalize dict or plain-string resume payloads into a keyed answer map."""
    if isinstance(raw_response, dict):
        if "answers" in raw_response and isinstance(raw_response["answers"], dict):
            return {str(k): str(v).strip() for k, v in raw_response["answers"].items() if str(v).strip()}
        if "answer_text" in raw_response and raw_response["answer_text"]:
            first_id = questions[0].id if questions else "clarification"
            return {first_id: str(raw_response["answer_text"]).strip()}
        return {
            str(k): str(v).strip()
            for k, v in raw_response.items()
            if k not in {"cancel", "approved"} and v is not None and str(v).strip()
        }
    if isinstance(raw_response, str) and raw_response.strip():
        first_id = questions[0].id if questions else "clarification"
        return {first_id: raw_response.strip()}
    return {}


def build_workflow_nodes(
    *,
    settings: Settings,
    llm_factory: Callable[[], Any],
    jobs_provider: JobsProvider,
    quota_tracker: QuotaTracker,
) -> dict[str, Callable[[MarketScoutState], dict[str, Any]]]:
    """Create all LangGraph node callables bound to settings, LLM factory, and jobs provider."""
    search_jobs_tool = create_search_jobs_tool(jobs_provider)

    def intake_hiring_request(state: MarketScoutState) -> dict[str, Any]:
        """Extract initial structured HiringRequest fields without inventing optional specs."""
        original_request = (state.get("original_request") or "").strip()
        if not original_request:
            return {
                "execution_status": "failed",
                "pipeline_stage": "intake_hiring_request",
                "error_message": "Hiring request text cannot be empty.",
            }

        try:
            llm = llm_factory()
            extracted = _invoke_structured(
                llm,
                HiringRequest,
                INTAKE_SYSTEM_PROMPT,
                f"Hiring request: {original_request}",
                max_retries=settings.max_llm_retries,
            )
            assert isinstance(extracted, HiringRequest)
        except Exception as exc:
            safe_msg = redact_text(str(exc), settings.secret_values())
            logger.exception("Intake extraction failed: %s", safe_msg)
            return {
                "execution_status": "failed",
                "pipeline_stage": "intake_hiring_request",
                "error_message": f"Failed to parse hiring request: {safe_msg}",
            }

        overrides = state.get("run_overrides") or {}
        (
            role_val,
            loc_val,
            country,
            seniority_val,
            work_mode_val,
            currency,
            user_fields,
            inferred_defaults,
            conflicts,
            assumptions,
        ) = _reconcile_request_and_overrides(
            extracted=extracted,
            original_request=original_request,
            overrides=overrides,
        )

        return {
            "original_request": original_request,
            "extracted_request": extracted.model_dump(mode="json"),
            "detected_conflicts": [c.model_dump(mode="json") for c in conflicts],
            "geographic_scope": _infer_geographic_scope(loc_val),
            "parsed_role": role_val,
            "parsed_location": loc_val,
            "country": country,
            "unsupported_country": extracted.unsupported_country,
            "seniority": seniority_val,
            "work_mode": work_mode_val,
            "currency": currency,
            "user_provided_fields": user_fields,
            "inferred_defaults": inferred_defaults,
            "assumptions": assumptions,
            "clarification_attempts": state.get("clarification_attempts", 0),
            "max_clarification_attempts": state.get(
                "max_clarification_attempts", settings.max_search_retries
            ),
            "search_retry_count": state.get("search_retry_count", 0),
            "duplicate_count": state.get("duplicate_count", 0),
            "plan_approved": False,
            "execution_status": "running",
            "pipeline_stage": "intake_hiring_request",
        }

    def validate_request(state: MarketScoutState) -> dict[str, Any]:
        """Validate extracted request clarity, detect conflicts, and build targeted clarification questions."""
        if state.get("execution_status") in {"failed", "cancelled"}:
            return {"pipeline_stage": "validate_request"}

        role = state.get("parsed_role")
        location = state.get("parsed_location")
        country = state.get("country")
        unsupported_country = state.get("unsupported_country")
        attempts = state.get("clarification_attempts", 0)
        max_attempts = state.get("max_clarification_attempts", 2)
        raw_conflicts = state.get("detected_conflicts") or []
        conflicts = [
            c if isinstance(c, ConflictRecord) else ConflictRecord.model_validate(c)
            for c in raw_conflicts
        ]

        issues: list[str] = []
        questions: list[ClarificationQuestion] = []

        for conflict in conflicts:
            issues.append(conflict.description)
            field_title = {
                "location": "Confirm hiring location",
                "role": "Confirm target job role",
                "seniority": "Confirm seniority level",
                "work_mode": "Confirm work mode",
                "currency": "Confirm reporting currency",
            }.get(conflict.field, f"Confirm {conflict.field}")
            questions.append(
                ClarificationQuestion(
                    id=f"conflict_{conflict.field}",
                    question=f"{field_title}: {conflict.description} Select the option you want to research.",
                    reason=f"Resolves conflicting '{conflict.field}' requirements before calling the Jobs API.",
                    suggested_options=conflict.options,
                    conflict_field=conflict.field,
                    request_value=conflict.request_value,
                    filter_value=conflict.filter_value,
                )
            )

        if _is_role_ambiguous(role) and not any(q.id == "conflict_role" for q in questions):
            issues.append(
                f"Target role '{role or 'unspecified'}' is too broad to distinguish discipline-specific postings."
            )
            questions.append(
                ClarificationQuestion(
                    id="role_specialization",
                    question=(
                        "Which specific role or engineering/domain specialization should we target "
                        "(e.g., Software Engineer, Data Engineer, DevOps Engineer, Data Analyst)?"
                    ),
                    reason="Clarifies the functional discipline so title matching and salary benchmarks stay accurate.",
                    suggested_options=[
                        "Software Engineer",
                        "Backend Engineer",
                        "Data Engineer",
                        "DevOps Engineer",
                    ],
                )
            )

        if unsupported_country and not country and not any(q.id == "conflict_location" for q in questions):
            issues.append(
                f"Market '{unsupported_country}' is outside the currently supported Adzuna markets ('us' and 'in')."
            )
            questions.append(
                ClarificationQuestion(
                    id="market_location",
                    question=(
                        f"'{unsupported_country}' is not supported yet. Should we run this research for "
                        "the United States ('us') or India ('in'), and in which city or region?"
                    ),
                    reason="Adzuna market coverage in this app is currently verified for United States and India.",
                    suggested_options=["United States (us)", "India (in)"],
                )
            )
        elif not country and not any(q.id == "conflict_location" for q in questions):
            issues.append("Target market country ('us' or 'in') could not be determined from location.")
            questions.append(
                ClarificationQuestion(
                    id="market_location",
                    question=(
                        "Which location and market should we target (United States or India, "
                        "such as Austin, Texas, Remote US, Bengaluru, or Mumbai)?"
                    ),
                    reason="Determines the Adzuna country endpoint and local salary currency.",
                    suggested_options=["United States (us)", "India (in)"],
                )
            )

        # Optional non-blocking refinement only when we are already pausing for non-conflict ambiguity.
        if questions and not conflicts and len(questions) < 3 and not state.get("seniority"):
            questions.append(
                ClarificationQuestion(
                    id="seniority",
                    question=(
                        "Optional: Is there a target seniority level (e.g., Junior, Mid-level, Senior, Staff), "
                        "or should all levels be included?"
                    ),
                    reason="Helps narrow title variants and compensation bands if you have a target level.",
                    suggested_options=["All levels", "Mid-level", "Senior", "Staff / Lead"],
                )
            )

        if not issues:
            return {
                "is_request_clear": True,
                "validation_issues": [],
                "clarification_questions": [],
                "detected_conflicts": [],
                "geographic_scope": _infer_geographic_scope(location),
                "execution_status": "running",
                "pipeline_stage": "validate_request",
            }

        if attempts >= max_attempts:
            if conflicts:
                conflict_fields = ", ".join(c.field for c in conflicts)
                return {
                    "is_request_clear": False,
                    "validation_issues": issues,
                    "clarification_questions": [],
                    "execution_status": "failed",
                    "pipeline_stage": "validate_request",
                    "error_message": (
                        f"Unresolved conflicting requirements ({conflict_fields}) remained after "
                        f"{max_attempts} clarification attempt(s). Please specify explicit non-conflicting values."
                    ),
                }
            if role and country in {"us", "in"}:
                fallback_location = location or ("United States" if country == "us" else "India")
                return {
                    "is_request_clear": True,
                    "parsed_location": fallback_location,
                    "geographic_scope": _infer_geographic_scope(fallback_location),
                    "validation_issues": issues,
                    "clarification_questions": [],
                    "warnings": [
                        f"Maximum clarification attempts ({max_attempts}) reached; proceeding with broad role scope '{role}'."
                    ],
                    "assumptions": [
                        f"Proceeded with broad role '{role}' in '{fallback_location}' after bounded clarification."
                    ],
                    "execution_status": "running",
                    "pipeline_stage": "validate_request",
                }
            return {
                "is_request_clear": False,
                "validation_issues": issues,
                "clarification_questions": [],
                "execution_status": "failed",
                "pipeline_stage": "validate_request",
                "error_message": (
                    "Could not resolve a specific target role and supported market ('us' or 'in') "
                    f"within {max_attempts} clarification attempts."
                ),
            }

        return {
            "is_request_clear": False,
            "validation_issues": issues,
            "clarification_questions": questions[:3],
            "execution_status": "awaiting_clarification",
            "pipeline_stage": "validate_request",
        }

    def human_clarification(state: MarketScoutState) -> dict[str, Any]:
        """Pause graph execution via LangGraph interrupt() until user answers arrive.

        Important: performs zero state mutations before interrupt() so replay on resume is idempotent.
        """
        questions = state.get("clarification_questions", [])
        payload = {
            "interrupt_type": "clarification",
            "message": "Please clarify the hiring request so search planning can target the right talent pool.",
            "attempt": state.get("clarification_attempts", 0) + 1,
            "max_attempts": state.get("max_clarification_attempts", 2),
            "questions": [
                q.model_dump() if isinstance(q, BaseModel) else q for q in questions
            ],
        }
        user_response = interrupt(payload)

        if isinstance(user_response, dict) and user_response.get("cancel"):
            return {
                "execution_status": "cancelled",
                "pipeline_stage": "human_clarification",
                "warnings": ["Run cancelled by user during clarification."],
            }

        normalized_answers = _normalize_clarification_answers(user_response, questions)
        return {
            "clarification_answers": normalized_answers,
            "execution_status": "running",
            "pipeline_stage": "human_clarification",
        }

    def merge_user_answers(state: MarketScoutState) -> dict[str, Any]:
        """Merge user clarification answers deterministically (including conflicts) and advance attempt counter."""
        if state.get("execution_status") == "cancelled":
            return {"pipeline_stage": "merge_user_answers"}

        questions = state.get("clarification_questions", [])
        answers = state.get("clarification_answers", {})
        next_attempt = state.get("clarification_attempts", 0) + 1
        raw_conflicts = state.get("detected_conflicts") or []
        remaining_conflicts: list[ConflictRecord] = [
            c if isinstance(c, ConflictRecord) else ConflictRecord.model_validate(c)
            for c in raw_conflicts
        ]

        if not answers:
            turn = ClarificationTurn(
                attempt=next_attempt,
                questions=questions,
                answers={},
                resolved_fields=[],
            )
            return {
                "clarification_attempts": next_attempt,
                "clarification_history": [turn],
                "warnings": [f"Clarification attempt {next_attempt} received empty answers."],
                "pipeline_stage": "merge_user_answers",
            }

        updated_role = state.get("parsed_role")
        updated_location = state.get("parsed_location")
        updated_country = state.get("country")
        updated_unsupported = state.get("unsupported_country")
        updated_seniority = state.get("seniority")
        updated_work_mode = state.get("work_mode")
        updated_currency = state.get("currency")
        inferred_defaults = dict(state.get("inferred_defaults") or {})
        resolved_fields: list[str] = []
        warnings_out: list[str] = []

        # Deterministic conflict resolution first
        still_unresolved: list[ConflictRecord] = []
        non_conflict_answers: dict[str, str] = {}
        for k, v in answers.items():
            if not k.startswith("conflict_"):
                non_conflict_answers[k] = v

        for conflict in remaining_conflicts:
            ans_key = f"conflict_{conflict.field}"
            raw_ans = (answers.get(ans_key) or "").strip()
            if not raw_ans:
                still_unresolved.append(conflict)
                continue

            ans_lower = raw_ans.lower()
            placeholder = raw_ans.lower().startswith("specify another")
            if placeholder:
                still_unresolved.append(conflict)
                warnings_out.append(
                    f"Clarification for '{conflict.field}' requested another value without specifying one."
                )
                continue

            if conflict.field == "location":
                # Check for contradictory dual-market answers (e.g. "Mumbai and USA")
                has_in = _infer_country_from_location(raw_ans) == "in" and any(
                    _contains_geo_term(ans_lower, t) for t in (*_IN_CITIES_AND_STATES, *_IN_COUNTRY_NAMES)
                )
                has_us = any(
                    _contains_geo_term(ans_lower, t) for t in (*_US_CITIES_AND_STATES, "united states", "usa")
                )
                if has_in and has_us:
                    still_unresolved.append(conflict)
                    warnings_out.append(
                        f"Clarification answer '{raw_ans}' cited both US and India markets; specify a single target location."
                    )
                    continue

                extracted_loc = _extract_explicit_location_from_text(raw_ans) or _clean_location_label(raw_ans)
                resolved_country = _infer_country_from_location(extracted_loc) or _infer_country_from_location(raw_ans)
                if resolved_country is None:
                    still_unresolved.append(conflict)
                    warnings_out.append(
                        f"Could not map '{raw_ans}' to a supported market ('us' or 'in')."
                    )
                    continue
                if extracted_loc and extracted_loc.lower() in {"mumbai, india"}:
                    extracted_loc = "Mumbai"
                elif extracted_loc and "," in extracted_loc:
                    head = extracted_loc.split(",", 1)[0].strip()
                    if head:
                        extracted_loc = head
                updated_location = extracted_loc or ("United States" if resolved_country == "us" else "India")
                updated_country = resolved_country
                updated_unsupported = None
                inferred_curr = _default_currency_for_country(resolved_country)
                if inferred_curr:
                    updated_currency = inferred_curr
                    inferred_defaults["currency"] = inferred_curr
                resolved_fields.extend(["location", "country"])

            elif conflict.field == "role":
                if raw_ans.lower() in _VAGUE_PHRASES or _is_role_ambiguous(raw_ans):
                    still_unresolved.append(conflict)
                    continue
                updated_role = raw_ans
                resolved_fields.append("role")

            elif conflict.field == "seniority":
                if "junior" in ans_lower and "senior" in ans_lower:
                    still_unresolved.append(conflict)
                    warnings_out.append("Contradictory seniority answer citing both Junior and Senior.")
                    continue
                if ans_lower in {"all", "all levels", "any", "any level"}:
                    updated_seniority = None
                else:
                    updated_seniority = raw_ans
                resolved_fields.append("seniority")

            elif conflict.field == "work_mode":
                if ("remote" in ans_lower and "onsite" in ans_lower) or ("remote" in ans_lower and "hybrid" in ans_lower):
                    still_unresolved.append(conflict)
                    warnings_out.append("Contradictory work mode answer citing multiple incompatible modes.")
                    continue
                if ans_lower in {"any", "any work mode", "all", "flexible"}:
                    updated_work_mode = None
                elif "remote" in ans_lower:
                    updated_work_mode = "remote"
                elif "hybrid" in ans_lower:
                    updated_work_mode = "hybrid"
                elif "onsite" in ans_lower or "on-site" in ans_lower:
                    updated_work_mode = "onsite"
                else:
                    still_unresolved.append(conflict)
                    continue
                resolved_fields.append("work_mode")

            elif conflict.field == "currency":
                if "usd" in ans_lower:
                    updated_currency = "USD"
                elif "inr" in ans_lower:
                    updated_currency = "INR"
                else:
                    still_unresolved.append(conflict)
                    continue
                resolved_fields.append("currency")

        # Run LLM structured merge only if there are non-conflict clarification answers to interpret
        merged: ClarificationMergeOutput | None = None
        if non_conflict_answers:
            context_prompt = (
                f"Original request: {state.get('original_request')}\n"
                f"Current role: {updated_role}\n"
                f"Current location: {updated_location}\n"
                f"Current country: {updated_country}\n"
                f"Current seniority: {updated_seniority}\n"
                f"Current work_mode: {updated_work_mode}\n"
                f"Questions asked: {[q.model_dump() if isinstance(q, BaseModel) else q for q in questions]}\n"
                f"User answers: {non_conflict_answers}"
            )

            try:
                llm = llm_factory()
                merged = _invoke_structured(
                    llm,
                    ClarificationMergeOutput,
                    CLARIFICATION_MERGE_SYSTEM_PROMPT,
                    context_prompt,
                    max_retries=settings.max_llm_retries,
                )
                assert isinstance(merged, ClarificationMergeOutput)
            except Exception as exc:
                safe_msg = redact_text(str(exc), settings.secret_values())
                logger.exception("Clarification merge failed: %s", safe_msg)
                return {
                    "execution_status": "failed",
                    "pipeline_stage": "merge_user_answers",
                    "error_message": f"Failed to interpret clarification answers: {safe_msg}",
                }

        if merged is not None:
            if merged.role and merged.role.strip() and merged.role.strip().lower() not in _VAGUE_PHRASES:
                updated_role = merged.role.strip()

            raw_answers_text = " ".join(str(v) for v in non_conflict_answers.values())
            location_question_asked = any(
                (q.id if isinstance(q, ClarificationQuestion) else q.get("id")) == "market_location"
                for q in questions
            )
            explicit_answer_loc = _extract_explicit_location_from_text(raw_answers_text)
            explicit_location_key = any(k in {"location", "market_location", "country"} for k in non_conflict_answers)
            user_addressed_location = (
                location_question_asked
                or explicit_location_key
                or explicit_answer_loc is not None
                or "location" in merged.user_provided_fields
                or "country" in merged.user_provided_fields
            )

            if user_addressed_location:
                candidate_loc = _clean_location_label(merged.location) or explicit_answer_loc
                updated_location = candidate_loc or updated_location
                inferred_new_country = _infer_country_from_location(updated_location)
                updated_country = inferred_new_country or merged.country or updated_country
                updated_unsupported = merged.unsupported_country if updated_country is None else None

            if merged.seniority:
                cand_sen = merged.seniority.strip()
                updated_seniority = (
                    None
                    if cand_sen.lower() in {"all", "all levels", "any", "any level", "none"}
                    else cand_sen
                )
            if merged.work_mode:
                updated_work_mode = merged.work_mode

            if merged.currency and "currency" in merged.user_provided_fields:
                updated_currency = merged.currency
            elif updated_country and (updated_country != state.get("country") or not updated_currency):
                inferred_curr = _default_currency_for_country(updated_country)
                if inferred_curr:
                    updated_currency = inferred_curr
                    inferred_defaults["currency"] = inferred_curr

            resolved_fields.extend(merged.user_provided_fields)

        user_fields = list(
            dict.fromkeys([*(state.get("user_provided_fields") or []), *resolved_fields])
        )

        turn = ClarificationTurn(
            attempt=next_attempt,
            questions=questions,
            answers=answers,
            resolved_fields=list(dict.fromkeys(resolved_fields)),
        )

        return {
            "parsed_role": updated_role,
            "parsed_location": updated_location,
            "geographic_scope": _infer_geographic_scope(updated_location),
            "country": updated_country,
            "unsupported_country": updated_unsupported,
            "seniority": updated_seniority,
            "work_mode": updated_work_mode,
            "currency": updated_currency,
            "detected_conflicts": [c.model_dump(mode="json") for c in still_unresolved],
            "user_provided_fields": user_fields,
            "inferred_defaults": inferred_defaults,
            "clarification_attempts": next_attempt,
            "clarification_history": [turn],
            "warnings": warnings_out,
            "execution_status": "running",
            "pipeline_stage": "merge_user_answers",
        }

    def generate_search_plan(state: MarketScoutState) -> dict[str, Any]:
        """Generate a structured SearchPlan using LLM output and configurable engineering defaults."""
        role = state.get("parsed_role") or ""
        country: SupportedCountry = state.get("country") or "us"
        location = state.get("parsed_location") or (
            "United States" if country == "us" else "India"
        )
        currency: CurrencyCode = state.get("currency") or (
            "USD" if country == "us" else "INR"
        )

        prompt = (
            f"Original request: {state.get('original_request')}\n"
            f"Canonical target role: {role}\n"
            f"Location: {location}\n"
            f"Country market code: {country}\n"
            f"Seniority: {state.get('seniority') or 'Not specified (open across levels)'}\n"
            f"Work mode: {state.get('work_mode') or 'Not specified (open across work modes)'}\n"
            f"Currency: {currency}\n"
        )

        try:
            llm = llm_factory()
            draft = _invoke_structured(
                llm,
                SearchPlanDraft,
                SEARCH_PLAN_SYSTEM_PROMPT,
                prompt,
                max_retries=settings.max_llm_retries,
            )
            assert isinstance(draft, SearchPlanDraft)

            overrides = state.get("run_overrides") or {}
            target_count = int(overrides.get("target_postings") or settings.target_postings)
            min_count = int(overrides.get("minimum_postings") or settings.minimum_postings)
            if min_count > target_count:
                min_count = target_count
            date_range = int(
                overrides.get("search_date_range_days") or settings.search_date_range_days
            )

            engineering_assumption = (
                f"Applied configurable engineering defaults: "
                f"target_posting_count={target_count}, "
                f"minimum_relevant_posting_threshold={min_count}, "
                f"date_range_days={date_range}, "
                f"max_search_retries={settings.max_search_retries}."
            )
            combined_assumptions = list(
                dict.fromkeys([*draft.search_assumptions, engineering_assumption])
            )

            plan = SearchPlan(
                canonical_role=draft.canonical_role.strip(),
                relevant_title_variants=draft.relevant_title_variants,
                location=location,
                country=country,
                geographic_scope=_infer_geographic_scope(location),
                seniority=state.get("seniority"),
                work_mode=state.get("work_mode"),
                date_range_days=date_range,
                target_posting_count=target_count,
                minimum_relevant_posting_threshold=min_count,
                max_search_retries=settings.max_search_retries,
                currency=currency,
                search_assumptions=combined_assumptions,
            )
        except Exception as exc:
            safe_msg = redact_text(str(exc), settings.secret_values())
            logger.exception("Search plan generation failed: %s", safe_msg)
            return {
                "execution_status": "failed",
                "pipeline_stage": "generate_search_plan",
                "error_message": f"Failed to generate validated search plan: {safe_msg}",
            }

        next_status = (
            "awaiting_plan_approval" if state.get("plan_approval_enabled", False) else "running"
        )
        return {
            "search_plan": plan,
            "assumptions": plan.search_assumptions,
            "execution_status": next_status,
            "pipeline_stage": "generate_search_plan",
        }

    def review_search_plan(state: MarketScoutState) -> dict[str, Any]:
        """Optional second interrupt() allowing user review or edits of the SearchPlan."""
        plan = state.get("search_plan")
        plan_payload = plan.model_dump() if isinstance(plan, BaseModel) else plan
        decision = interrupt(
            {
                "interrupt_type": "plan_approval",
                "message": "Review, approve, or edit the generated SearchPlan before retrieval.",
                "search_plan": plan_payload,
            }
        )
        return {
            "plan_review_response": decision if isinstance(decision, dict) else {"approved": bool(decision)},
            "execution_status": "running",
            "pipeline_stage": "review_search_plan",
        }

    def validate_search_plan(state: MarketScoutState) -> dict[str, Any]:
        """Apply any approved plan edits and validate SearchPlan invariants."""
        if state.get("execution_status") == "failed":
            return {"pipeline_stage": "validate_search_plan"}

        plan = state.get("search_plan")
        if plan is None:
            return {
                "plan_approved": False,
                "execution_status": "failed",
                "pipeline_stage": "validate_search_plan",
                "error_message": "Search plan is missing during validation.",
            }

        review = state.get("plan_review_response")
        if state.get("plan_approval_enabled", False) and review is not None:
            if review.get("cancel") or review.get("approved") is False:
                return {
                    "plan_approved": False,
                    "execution_status": "cancelled",
                    "pipeline_stage": "validate_search_plan",
                    "warnings": ["Run cancelled during search plan review."],
                }
            edits = review.get("plan_edits") or review.get("edits")
            if isinstance(edits, dict) and edits:
                allowed_edit_keys = {
                    "canonical_role",
                    "relevant_title_variants",
                    "location",
                    "seniority",
                    "work_mode",
                    "date_range_days",
                    "target_posting_count",
                    "minimum_relevant_posting_threshold",
                    "max_search_retries",
                    "search_assumptions",
                }
                base_data = plan.model_dump() if isinstance(plan, BaseModel) else dict(plan)
                for key, val in edits.items():
                    if key in allowed_edit_keys:
                        base_data[key] = val
                base_data["geographic_scope"] = _infer_geographic_scope(
                    str(base_data.get("location") or "")
                )
                try:
                    plan = SearchPlan.model_validate(base_data)
                except ValidationError as exc:
                    return {
                        "plan_approved": False,
                        "execution_status": "failed",
                        "pipeline_stage": "validate_search_plan",
                        "error_message": f"Edited search plan failed validation: {exc}",
                    }

        try:
            validated_plan = (
                plan if isinstance(plan, SearchPlan) else SearchPlan.model_validate(plan)
            )
        except ValidationError as exc:
            return {
                "plan_approved": False,
                "execution_status": "failed",
                "pipeline_stage": "validate_search_plan",
                "error_message": f"Search plan failed validation: {exc}",
            }

        return {
            "search_plan": validated_plan,
            "geographic_scope": validated_plan.geographic_scope,
            "plan_approved": True,
            "execution_status": "running",
            "pipeline_stage": "validate_search_plan",
        }

    # --- Phase 3: Model-driven Jobs Retrieval, Normalization, Filtering & Broadening ---

    def search_agent(state: MarketScoutState) -> dict[str, Any]:
        """LLM-driven search agent binding `search_jobs` tool and choosing permitted args."""
        plan = state.get("search_plan")
        if plan is None:
            return {
                "fatal_provider_error": True,
                "warnings": ["Cannot execute job search without a validated SearchPlan."],
                "pipeline_stage": "search_agent",
            }
        validated_plan = plan if isinstance(plan, SearchPlan) else SearchPlan.model_validate(plan)

        tool_calls_used = int(state.get("tool_calls_used", 0))
        if state.get("fatal_provider_error") or tool_calls_used >= settings.per_run_tool_call_limit:
            return {
                "tool_messages": [
                    AIMessage(
                        content=(
                            "Stopping further tool calls because tool budget was reached or "
                            "an unrecoverable provider error occurred."
                        )
                    )
                ],
                "pipeline_stage": "search_agent",
            }

        retry_count = int(state.get("search_retry_count", 0))
        max_days = int(state.get("effective_max_days_old") or validated_plan.date_range_days)
        remaining_calls = max(0, settings.per_run_tool_call_limit - tool_calls_used)
        executed_queries = state.get("executed_search_queries") or []
        broadening_guidance = state.get("broadening_guidance") or "Initial search attempt: target canonical_role or primary variant."

        context_prompt = (
            f"SearchPlan:\n"
            f"- canonical_role: {validated_plan.canonical_role}\n"
            f"- relevant_title_variants: {validated_plan.relevant_title_variants}\n"
            f"- location: {validated_plan.location}\n"
            f"- country: {validated_plan.country}\n"
            f"- seniority: {validated_plan.seniority or 'open'}\n"
            f"- work_mode: {validated_plan.work_mode or 'open'}\n"
            f"- allowed max_days_old: {max_days}\n"
            f"- target_posting_count: {validated_plan.target_posting_count}\n"
            f"- minimum_relevant_posting_threshold: {validated_plan.minimum_relevant_posting_threshold}\n"
            f"Current search_retry_count: {retry_count}\n"
            f"Broadening guidance: {broadening_guidance}\n"
            f"Remaining tool call budget for this run: {remaining_calls}\n"
            f"Already executed queries (do NOT repeat): {executed_queries}\n"
            f"Current cumulative unique/relevant counts: fetched={state.get('fetched_posting_count', 0)}, "
            f"relevant={len(state.get('relevant_postings') or [])}."
        )

        existing_tool_msgs = state.get("tool_messages") or []
        plan_seed_msg = HumanMessage(
            content=(
                f"Execute job search for '{validated_plan.canonical_role}' in "
                f"{validated_plan.location} ({validated_plan.country}) following the approved SearchPlan."
            )
        )
        if existing_tool_msgs and isinstance(existing_tool_msgs[-1], ToolMessage):
            messages: list[Any] = [
                SystemMessage(content=SEARCH_AGENT_SYSTEM_PROMPT),
                HumanMessage(content=context_prompt),
                *existing_tool_msgs,
            ]
        elif existing_tool_msgs:
            messages = [
                SystemMessage(content=SEARCH_AGENT_SYSTEM_PROMPT),
                plan_seed_msg,
                *existing_tool_msgs,
                HumanMessage(content=context_prompt),
            ]
        else:
            messages = [
                SystemMessage(content=SEARCH_AGENT_SYSTEM_PROMPT),
                HumanMessage(content=context_prompt),
            ]

        try:
            llm = llm_factory()
            bound_llm = llm.bind_tools([search_jobs_tool])
            ai_response = bound_llm.invoke(messages)
            if not isinstance(ai_response, AIMessage):
                ai_response = AIMessage(
                    content=str(getattr(ai_response, "content", "")),
                    tool_calls=getattr(ai_response, "tool_calls", []) or [],
                )
        except Exception as exc:
            safe_msg = redact_text(str(exc), settings.secret_values())
            logger.exception("Search agent LLM invocation failed: %s", safe_msg)
            return {
                "fatal_provider_error": True,
                "warnings": [f"Search agent halted due to LLM error: {safe_msg}"],
                "tool_execution_metadata": [
                    {"node": "search_agent", "status": "error", "error": safe_msg}
                ],
                "pipeline_stage": "search_agent",
            }

        return {
            "tool_messages": [ai_response],
            "pipeline_stage": "search_agent",
        }

    def execute_jobs_api_tool(state: MarketScoutState) -> dict[str, Any]:
        """Execute LLM-requested `search_jobs` tool calls with validation, quota, and error guards."""
        plan = state.get("search_plan")
        if plan is None:
            return {
                "fatal_provider_error": True,
                "pipeline_stage": "execute_jobs_api_tool",
            }
        validated_plan = plan if isinstance(plan, SearchPlan) else SearchPlan.model_validate(plan)

        messages = state.get("tool_messages") or []
        last_msg = messages[-1] if messages else None
        tool_calls = getattr(last_msg, "tool_calls", None) or []

        retry_count = int(state.get("search_retry_count", 0))
        tool_calls_used = int(state.get("tool_calls_used", 0))
        seen_queries = set(state.get("executed_search_queries") or [])

        new_tool_messages: list[ToolMessage] = []
        new_postings: list[dict[str, Any]] = []
        new_query_keys: list[str] = []
        new_metadata: list[dict[str, Any]] = []
        new_warnings: list[str] = []
        fatal_error = bool(state.get("fatal_provider_error", False))

        for call in tool_calls:
            call_id = str(call.get("id") or "tool_call")
            call_name = str(call.get("name") or "")
            raw_args = call.get("args") or {}

            if fatal_error:
                new_tool_messages.append(
                    ToolMessage(
                        content=json.dumps({"error": "Aborted due to earlier fatal provider error."}),
                        tool_call_id=call_id,
                    )
                )
                continue

            if tool_calls_used >= settings.per_run_tool_call_limit:
                new_warnings.append(
                    f"Per-run tool call limit ({settings.per_run_tool_call_limit}) reached."
                )
                new_tool_messages.append(
                    ToolMessage(
                        content=json.dumps(
                            {
                                "error": "Per-run tool call limit reached.",
                                "tool_calls_used": tool_calls_used,
                            }
                        ),
                        tool_call_id=call_id,
                    )
                )
                new_metadata.append(
                    {
                        "node": "execute_jobs_api_tool",
                        "search_attempt": retry_count,
                        "tool_name": call_name,
                        "status": "blocked_tool_limit",
                    }
                )
                continue

            if call_name != "search_jobs":
                new_tool_messages.append(
                    ToolMessage(
                        content=json.dumps({"error": f"Unknown tool '{call_name}'."}),
                        tool_call_id=call_id,
                    )
                )
                continue

            try:
                validated_args = validate_tool_args_against_plan(
                    raw_args,
                    validated_plan,
                    search_retry_count=retry_count,
                    settings=settings,
                )
            except (ToolArgumentValidationError, ValidationError) as exc:
                err_msg = redact_text(str(exc), settings.secret_values())
                new_warnings.append(f"Rejected invalid search_jobs arguments: {err_msg}")
                new_metadata.append(
                    {
                        "node": "execute_jobs_api_tool",
                        "search_attempt": retry_count,
                        "tool_name": "search_jobs",
                        "raw_arguments": raw_args,
                        "status": "validation_error",
                        "error": err_msg,
                    }
                )
                new_tool_messages.append(
                    ToolMessage(
                        content=json.dumps({"error": err_msg}),
                        tool_call_id=call_id,
                    )
                )
                tool_calls_used += 1
                continue

            qkey = canonical_query_key(
                provider=jobs_provider.provider_name,
                country=validated_args.country,
                job_title=validated_args.job_title,
                location=validated_args.location,
                page=validated_args.page,
                results_per_page=validated_args.results_per_page,
                max_days_old=validated_args.max_days_old,
            )

            if qkey in seen_queries:
                quota_tracker.record_duplicate_blocked()
                msg = f"Duplicate query skipped to conserve quota: {qkey}"
                new_warnings.append(msg)
                new_metadata.append(
                    {
                        "node": "execute_jobs_api_tool",
                        "search_attempt": retry_count,
                        "tool_name": "search_jobs",
                        "arguments": validated_args.model_dump(),
                        "status": "duplicate_query_blocked",
                    }
                )
                new_tool_messages.append(
                    ToolMessage(
                        content=json.dumps({"error": msg}),
                        tool_call_id=call_id,
                    )
                )
                tool_calls_used += 1
                continue

            tool_calls_used += 1
            seen_queries.add(qkey)
            new_query_keys.append(qkey)

            try:
                raw_json = search_jobs_tool.invoke(validated_args.model_dump())
                parsed_result = ProviderSearchResult.model_validate_json(raw_json)
                fetched = [p.model_dump(mode="json") for p in parsed_result.postings]
                new_postings.extend(fetched)

                sample_titles = [p.title for p in parsed_result.postings[:5]]
                summary_payload = {
                    "provider": parsed_result.provider,
                    "country": parsed_result.country,
                    "query_used": parsed_result.query_used,
                    "location_used": parsed_result.location_used,
                    "page": parsed_result.page,
                    "total_available": parsed_result.total_available,
                    "fetched_count": len(parsed_result.postings),
                    "sample_titles": sample_titles,
                }
                new_tool_messages.append(
                    ToolMessage(
                        content=json.dumps(summary_payload),
                        tool_call_id=call_id,
                    )
                )
                new_metadata.append(
                    {
                        "node": "execute_jobs_api_tool",
                        "search_attempt": retry_count,
                        "tool_name": "search_jobs",
                        "arguments": validated_args.model_dump(),
                        "total_available": parsed_result.total_available,
                        "fetched_count": len(parsed_result.postings),
                        "quota_snapshot": quota_tracker.snapshot(),
                        "status": "success",
                    }
                )
            except (ProviderAuthError, QuotaExceededError) as exc:
                fatal_error = True
                err_msg = redact_text(str(exc), settings.secret_values())
                new_warnings.append(err_msg)
                new_metadata.append(
                    {
                        "node": "execute_jobs_api_tool",
                        "search_attempt": retry_count,
                        "tool_name": "search_jobs",
                        "arguments": validated_args.model_dump(),
                        "status": "fatal_provider_error",
                        "error": err_msg,
                        "quota_snapshot": quota_tracker.snapshot(),
                    }
                )
                new_tool_messages.append(
                    ToolMessage(
                        content=json.dumps({"error": err_msg, "fatal": True}),
                        tool_call_id=call_id,
                    )
                )
            except (JobsProviderError, Exception) as exc:
                err_msg = redact_text(str(exc), settings.secret_values())
                new_warnings.append(f"Jobs provider request failed (partial results preserved): {err_msg}")
                new_metadata.append(
                    {
                        "node": "execute_jobs_api_tool",
                        "search_attempt": retry_count,
                        "tool_name": "search_jobs",
                        "arguments": validated_args.model_dump(),
                        "status": "provider_error",
                        "error": err_msg,
                        "quota_snapshot": quota_tracker.snapshot(),
                    }
                )
                new_tool_messages.append(
                    ToolMessage(
                        content=json.dumps({"error": err_msg, "partial_results_preserved": True}),
                        tool_call_id=call_id,
                    )
                )

        return {
            "tool_messages": new_tool_messages,
            "raw_postings": new_postings,
            "executed_search_queries": new_query_keys,
            "tool_calls_used": tool_calls_used,
            "tool_execution_metadata": new_metadata,
            "warnings": new_warnings,
            "fatal_provider_error": fatal_error,
            "pipeline_stage": "execute_jobs_api_tool",
        }

    def normalize_and_deduplicate(state: MarketScoutState) -> dict[str, Any]:
        """Deduplicate cumulative raw postings using IDs, canonical URLs, and conservative fingerprints."""
        raw_postings = state.get("raw_postings") or []
        outcome = deduplicate_postings(raw_postings)
        return {
            "relevant_postings": [p.model_dump(mode="json") for p in outcome.unique_postings],
            "fetched_posting_count": outcome.fetched_count,
            "duplicate_count": outcome.duplicate_count,
            "unique_posting_count": outcome.unique_count,
            "tool_execution_metadata": [
                {
                    "node": "normalize_and_deduplicate",
                    "search_attempt": state.get("search_retry_count", 0),
                    "fetched_count": outcome.fetched_count,
                    "duplicate_count": outcome.duplicate_count,
                    "unique_count": outcome.unique_count,
                    "duplicate_methods": outcome.duplicate_method_counts,
                }
            ],
            "pipeline_stage": "normalize_and_deduplicate",
        }

    def filter_relevant_postings(state: MarketScoutState) -> dict[str, Any]:
        """Filter unique postings against SearchPlan using deterministic + bounded LLM rules."""
        plan = state.get("search_plan")
        if plan is None:
            return {"pipeline_stage": "filter_relevant_postings"}
        validated_plan = plan if isinstance(plan, SearchPlan) else SearchPlan.model_validate(plan)

        unique_dicts = state.get("relevant_postings") or []
        unique_postings = [
            p if isinstance(p, JobPosting) else JobPosting.model_validate(p)
            for p in unique_dicts
        ]
        outcome = run_relevance_filter(
            unique_postings,
            validated_plan,
            llm_factory=llm_factory,
        )

        retry_num = int(state.get("search_retry_count", 0))
        existing_history = [dict(h) for h in (state.get("broadening_history") or [])]
        if retry_num > 0 and existing_history:
            latest_entry = existing_history[-1]
            if int(latest_entry.get("retry_number", 0)) == retry_num:
                fetched_total = int(state.get("fetched_posting_count", len(unique_postings)))
                latest_entry["additional_retrieved"] = max(
                    0,
                    fetched_total - int(latest_entry.get("retrieved_before_retry", 0)),
                )
                latest_entry["additional_relevant"] = max(
                    0,
                    len(outcome.relevant_postings) - int(latest_entry.get("relevant_before_retry", 0)),
                )

        return {
            "relevant_postings": [p.model_dump(mode="json") for p in outcome.relevant_postings],
            "rejected_posting_count": len(outcome.rejected_postings),
            "rejection_reasons_summary": outcome.rejection_reasons_summary,
            "broadening_history": existing_history,
            "tool_execution_metadata": [
                {
                    "node": "filter_relevant_postings",
                    "search_attempt": retry_num,
                    "relevant_count": len(outcome.relevant_postings),
                    "rejected_count": len(outcome.rejected_postings),
                    "rejection_reasons": outcome.rejection_reasons_summary,
                    "llm_classified_count": outcome.llm_classified_count,
                }
            ],
            "pipeline_stage": "filter_relevant_postings",
        }

    def broaden_search(state: MarketScoutState) -> dict[str, Any]:
        """Broaden search strategy within the strict 2-retry bound without altering geo/seniority/work_mode."""
        plan = state.get("search_plan")
        validated_plan = (
            plan if isinstance(plan, SearchPlan) else SearchPlan.model_validate(plan)
        ) if plan is not None else None

        next_retry = int(state.get("search_retry_count", 0)) + 1
        relevant_count = len(state.get("relevant_postings") or [])
        fetched_before = int(state.get("fetched_posting_count", 0))
        threshold = validated_plan.minimum_relevant_posting_threshold if validated_plan else 30
        prev_days = int(
            state.get("effective_max_days_old")
            or (validated_plan.date_range_days if validated_plan else settings.search_date_range_days)
        )

        if next_retry == 1:
            strategy = "retry_1_expand_titles"
            reason = (
                f"Relevant postings ({relevant_count}) remained below minimum threshold ({threshold}); "
                "expanding search to equivalent job title variants."
            )
            guidance = (
                f"Retry 1 (broadening titles): Relevant postings ({relevant_count}) are below threshold "
                f"({threshold}). Query alternative equivalent job titles from relevant_title_variants "
                f"and drop overly restrictive modifiers, while preserving country, location, seniority, and work_mode."
            )
            effective_days = validated_plan.date_range_days if validated_plan else settings.search_date_range_days
        else:
            strategy = "retry_2_expand_date_range"
            base_days = validated_plan.date_range_days if validated_plan else settings.search_date_range_days
            effective_days = min(max(base_days * 2, 60), settings.max_expanded_date_range_days)
            reason = (
                f"Relevant postings ({relevant_count}) remained below minimum threshold ({threshold}) after Retry 1; "
                f"expanding posting age window from {prev_days} to {effective_days} days."
            )
            guidance = (
                f"Retry 2 (expanding date range to {effective_days} days): Relevant postings ({relevant_count}) "
                f"remain below threshold ({threshold}). Search broader relevant role variants with "
                f"max_days_old={effective_days} while preserving country, location, seniority, and work_mode."
            )

        history_list = [dict(h) for h in (state.get("broadening_history") or [])]
        history_list.append(
            {
                "retry_number": next_retry,
                "strategy": strategy,
                "reason": reason,
                "previous_params": {
                    "role": validated_plan.canonical_role if validated_plan else state.get("parsed_role"),
                    "location": validated_plan.location if validated_plan else state.get("parsed_location"),
                    "country": validated_plan.country if validated_plan else state.get("country"),
                    "max_days_old": prev_days,
                },
                "updated_params": {
                    "title_variants": (
                        validated_plan.relevant_title_variants
                        if validated_plan
                        else []
                    ),
                    "location": validated_plan.location if validated_plan else state.get("parsed_location"),
                    "country": validated_plan.country if validated_plan else state.get("country"),
                    "max_days_old": effective_days,
                },
                "retrieved_before_retry": fetched_before,
                "relevant_before_retry": relevant_count,
                "additional_retrieved": 0,
                "additional_relevant": 0,
            }
        )

        return {
            "search_retry_count": next_retry,
            "broadening_guidance": guidance,
            "broadening_history": history_list,
            "effective_max_days_old": effective_days,
            "assumptions": [guidance],
            "tool_execution_metadata": [
                {
                    "node": "broaden_search",
                    "search_attempt": next_retry,
                    "strategy": strategy,
                    "reason": reason,
                    "effective_max_days_old": effective_days,
                    "relevant_count_before_retry": relevant_count,
                }
            ],
            "pipeline_stage": "broaden_search",
        }

    # --- Phase 4: Batch Analysis, Deterministic Metrics & Validated Market Brief ---

    def prepare_analysis_batches(state: MarketScoutState) -> dict[str, Any]:
        """Partition relevant postings sequentially and record explicit search termination reason."""
        plan = state.get("search_plan")
        validated_plan = (
            plan if isinstance(plan, SearchPlan) else SearchPlan.model_validate(plan)
        ) if plan is not None else None
        relevant_dicts = state.get("relevant_postings") or []
        relevant_count = len(relevant_dicts)
        retries_used = int(state.get("search_retry_count", 0))
        tool_calls_used = int(state.get("tool_calls_used", 0))
        warnings: list[str] = []

        if state.get("fatal_provider_error"):
            termination_reason = "fatal_provider_error"
        elif validated_plan is not None and relevant_count >= validated_plan.target_posting_count:
            termination_reason = "target_reached"
        elif validated_plan is not None and relevant_count >= validated_plan.minimum_relevant_posting_threshold:
            termination_reason = "minimum_threshold_met"
        elif quota_tracker.remaining_budget <= 0:
            termination_reason = "quota_exhausted"
            warnings.append("Live API request quota exhausted before reaching minimum relevant threshold.")
        elif tool_calls_used >= settings.per_run_tool_call_limit:
            termination_reason = "tool_call_limit_reached"
        elif retries_used >= min(
            validated_plan.max_search_retries if validated_plan else 2,
            2,
        ):
            termination_reason = "max_search_retries_exhausted"
        else:
            termination_reason = "completed_below_threshold"

        if validated_plan is not None and relevant_count < validated_plan.minimum_relevant_posting_threshold:
            warnings.append(
                f"Threshold unmet ({relevant_count}/{validated_plan.minimum_relevant_posting_threshold} relevant postings, "
                f"target={validated_plan.target_posting_count}, termination_reason={termination_reason} after {retries_used} broadening retries); "
                "proceeding with available evidence."
            )

        batches = create_analysis_batches(
            relevant_dicts,
            batch_size=settings.batch_size,
            max_estimated_tokens=settings.max_batch_estimated_tokens,
        )
        serialized_batches = [[p.model_dump(mode="json") for p in batch] for batch in batches]

        return {
            "analysis_batches": serialized_batches,
            "search_termination_reason": termination_reason,
            "warnings": warnings,
            "tool_execution_metadata": [
                {
                    "node": "prepare_analysis_batches",
                    "relevant_posting_count": relevant_count,
                    "batch_count": len(serialized_batches),
                    "batch_size_limit": settings.batch_size,
                    "max_batch_estimated_tokens": settings.max_batch_estimated_tokens,
                    "search_termination_reason": termination_reason,
                }
            ],
            "pipeline_stage": "prepare_analysis_batches",
        }

    def analyze_postings(state: MarketScoutState) -> dict[str, Any]:
        """Extract skills per batch using structured LLM output with prompt-injection boundaries."""
        batches = state.get("analysis_batches") or []
        total_relevant = len(state.get("relevant_postings") or [])

        if not batches:
            empty_cov = AnalysisCoverage(
                total_relevant_postings=total_relevant,
                total_batches=0,
                succeeded_batches=0,
                failed_batches=0,
                analyzed_posting_count=0,
                unanalyzed_posting_count=total_relevant,
                extraction_coverage=1.0 if total_relevant == 0 else 0.0,
                batch_success_rate=1.0 if total_relevant == 0 else 0.0,
                batches=[],
            )
            return {
                "analysis_coverage": empty_cov.model_dump(mode="json"),
                "unanalyzed_posting_count": total_relevant,
                "pipeline_stage": "analyze_postings",
            }

        batch_records: list[BatchExecutionRecord] = []
        extractions: list[PostingSkillExtraction] = []
        seen_posting_ids: set[str] = set()
        warnings: list[str] = []
        succeeded_batches = 0
        failed_batches = 0

        for idx, batch_dicts in enumerate(batches, start=1):
            batch_postings = [JobPosting.model_validate(item) for item in batch_dicts]
            posting_ids = [p.provider_job_id for p in batch_postings]
            valid_batch_ids = set(posting_ids)
            est_tokens = sum(estimate_posting_tokens(p) for p in batch_postings)

            blocks: list[str] = []
            for p in batch_postings:
                desc_text = p.description or "(No description provided by provider)"
                blocks.append(
                    f'<untrusted_job_posting id="{p.provider_job_id}">\n'
                    f"Title: {p.title}\n"
                    f"Employer: {p.employer or 'Unknown'}\n"
                    f"Description:\n{desc_text}\n"
                    f"</untrusted_job_posting>"
                )
            user_prompt = (
                f"Batch {idx} of {len(batches)} ({len(batch_postings)} postings).\n"
                "Extract explicitly stated skills for each posting ID.\n\n"
                + "\n\n".join(blocks)
            )

            try:
                llm = llm_factory()
                parsed = _invoke_structured(
                    llm,
                    PostingBatchAnalysisOutput,
                    BATCH_EXTRACTION_SYSTEM_PROMPT,
                    user_prompt,
                    max_retries=settings.max_llm_retries,
                )
                assert isinstance(parsed, PostingBatchAnalysisOutput)
                batch_added = 0
                for item in parsed.postings:
                    if item.provider_job_id in valid_batch_ids and item.provider_job_id not in seen_posting_ids:
                        seen_posting_ids.add(item.provider_job_id)
                        extractions.append(item)
                        batch_added += 1

                # Ensure postings with no extracted skills returned still count as analyzed in succeeded batch.
                for pid in posting_ids:
                    if pid not in seen_posting_ids:
                        seen_posting_ids.add(pid)
                        extractions.append(PostingSkillExtraction(provider_job_id=pid))

                succeeded_batches += 1
                batch_records.append(
                    BatchExecutionRecord(
                        batch_id=f"batch-{idx:03d}",
                        batch_index=idx,
                        posting_ids=posting_ids,
                        estimated_tokens=est_tokens,
                        status="succeeded",
                        extracted_count=batch_added,
                    )
                )
            except Exception as exc:
                failed_batches += 1
                safe_err = redact_text(str(exc), settings.secret_values())
                logger.warning("Batch %s/%s extraction failed: %s", idx, len(batches), safe_err)
                warnings.append(f"Analysis batch {idx}/{len(batches)} failed: {safe_err}")
                batch_records.append(
                    BatchExecutionRecord(
                        batch_id=f"batch-{idx:03d}",
                        batch_index=idx,
                        posting_ids=posting_ids,
                        estimated_tokens=est_tokens,
                        status="failed",
                        extracted_count=0,
                        error=safe_err,
                    )
                )

        total_batches = len(batches)
        analyzed_count = len(seen_posting_ids)
        unanalyzed_count = max(0, total_relevant - analyzed_count)
        coverage = AnalysisCoverage(
            total_relevant_postings=total_relevant,
            total_batches=total_batches,
            succeeded_batches=succeeded_batches,
            failed_batches=failed_batches,
            analyzed_posting_count=analyzed_count,
            unanalyzed_posting_count=unanalyzed_count,
            extraction_coverage=round(analyzed_count / total_relevant, 4) if total_relevant else 1.0,
            batch_success_rate=round(succeeded_batches / total_batches, 4) if total_batches else 1.0,
            batches=batch_records,
        )

        return {
            "batch_analysis_results": [e.model_dump(mode="json") for e in extractions],
            "analysis_coverage": coverage.model_dump(mode="json"),
            "unanalyzed_posting_count": unanalyzed_count,
            "warnings": warnings,
            "tool_execution_metadata": [
                {
                    "node": "analyze_postings",
                    "total_batches": total_batches,
                    "succeeded_batches": succeeded_batches,
                    "failed_batches": failed_batches,
                    "analyzed_posting_count": analyzed_count,
                    "unanalyzed_posting_count": unanalyzed_count,
                }
            ],
            "pipeline_stage": "analyze_postings",
        }

    def merge_and_calculate_metrics(state: MarketScoutState) -> dict[str, Any]:
        """Compute deterministic NumPy demand, compensation, skill, confidence, and outlook metrics."""
        plan_raw = state.get("search_plan")
        if plan_raw is None:
            return {
                "execution_status": "failed",
                "error_message": "Cannot compute market metrics without a validated SearchPlan.",
                "pipeline_stage": "merge_and_calculate_metrics",
            }
        plan = plan_raw if isinstance(plan_raw, SearchPlan) else SearchPlan.model_validate(plan_raw)

        relevant_postings = [
            p if isinstance(p, JobPosting) else JobPosting.model_validate(p)
            for p in (state.get("relevant_postings") or [])
        ]
        raw_extractions = state.get("batch_analysis_results") or []
        deduped_extractions: list[PostingSkillExtraction] = []
        seen_ext_ids: set[str] = set()
        for item in raw_extractions:
            ext = item if isinstance(item, PostingSkillExtraction) else PostingSkillExtraction.model_validate(item)
            if ext.provider_job_id not in seen_ext_ids:
                seen_ext_ids.add(ext.provider_job_id)
                deduped_extractions.append(ext)

        cov_raw = state.get("analysis_coverage")
        coverage = (
            AnalysisCoverage.model_validate(cov_raw)
            if cov_raw is not None
            else AnalysisCoverage(
                total_relevant_postings=len(relevant_postings),
                total_batches=0,
                succeeded_batches=0,
                failed_batches=0,
                analyzed_posting_count=len(deduped_extractions),
                unanalyzed_posting_count=max(0, len(relevant_postings) - len(deduped_extractions)),
                extraction_coverage=(
                    round(len(deduped_extractions) / len(relevant_postings), 4)
                    if relevant_postings
                    else 1.0
                ),
                batch_success_rate=1.0 if len(relevant_postings) == 0 else 0.0,
                batches=[],
            )
        )

        provider_totals = [
            int(entry["total_available"])
            for entry in (state.get("tool_execution_metadata") or [])
            if entry.get("node") == "execute_jobs_api_tool"
            and entry.get("status") == "success"
            and entry.get("total_available") is not None
        ]
        provider_reported_total = max(provider_totals) if provider_totals else None

        metrics = compute_market_metrics(
            postings=relevant_postings,
            extractions=deduped_extractions,
            analysis_coverage=coverage,
            plan=plan,
            retrieved_count=int(state.get("fetched_posting_count", len(state.get("raw_postings") or []))),
            unique_count=int(state.get("unique_posting_count", len(relevant_postings))),
            provider_reported_total=provider_reported_total,
        )

        return {
            "computed_market_metrics": metrics.model_dump(mode="json"),
            "assumptions": metrics.compensation.conversion_assumptions,
            "warnings": metrics.compensation.limitations,
            "pipeline_stage": "merge_and_calculate_metrics",
        }

    def generate_structured_market_brief(state: MarketScoutState) -> dict[str, Any]:
        """Synthesize and validate the final Pydantic MarketBrief from computed metrics."""
        plan_raw = state.get("search_plan")
        metrics_raw = state.get("computed_market_metrics")
        if plan_raw is None or metrics_raw is None:
            return {
                "execution_status": "failed",
                "error_message": "Cannot synthesize MarketBrief without SearchPlan and ComputedMarketMetrics.",
                "pipeline_stage": "generate_structured_market_brief",
            }

        plan = plan_raw if isinstance(plan_raw, SearchPlan) else SearchPlan.model_validate(plan_raw)
        metrics = ComputedMarketMetrics.model_validate(metrics_raw)
        relevant_postings = [
            p if isinstance(p, JobPosting) else JobPosting.model_validate(p)
            for p in (state.get("relevant_postings") or [])
        ]

        brief, brief_warnings = synthesize_market_brief(
            metrics=metrics,
            postings=relevant_postings,
            plan=plan,
            state=dict(state),
            settings=settings,
            llm_factory=llm_factory,
        )

        return {
            "final_market_brief": brief.model_dump(mode="json"),
            "warnings": brief_warnings,
            "pipeline_stage": "generate_structured_market_brief",
        }

    def validate_and_export(state: MarketScoutState) -> dict[str, Any]:
        """Validate final MarketBrief and ComputedMarketMetrics before marking run completed."""
        brief_raw = state.get("final_market_brief")
        metrics_raw = state.get("computed_market_metrics")
        if brief_raw is None or metrics_raw is None:
            return {
                "execution_status": "failed",
                "error_message": "Final brief or metrics missing during export validation.",
                "pipeline_stage": "validate_and_export",
            }
        try:
            validated_brief = MarketBrief.model_validate(brief_raw)
            ComputedMarketMetrics.model_validate(metrics_raw)
            _ = render_brief_markdown(validated_brief)
        except Exception as exc:
            safe_err = redact_text(str(exc), settings.secret_values())
            return {
                "execution_status": "failed",
                "error_message": f"Final brief export validation failed: {safe_err}",
                "pipeline_stage": "validate_and_export",
            }

        return {
            "final_market_brief": validated_brief.model_dump(mode="json"),
            "execution_status": "completed",
            "pipeline_stage": "validate_and_export",
        }

    return {
        "intake_hiring_request": intake_hiring_request,
        "validate_request": validate_request,
        "human_clarification": human_clarification,
        "merge_user_answers": merge_user_answers,
        "generate_search_plan": generate_search_plan,
        "review_search_plan": review_search_plan,
        "validate_search_plan": validate_search_plan,
        "search_agent": search_agent,
        "execute_jobs_api_tool": execute_jobs_api_tool,
        "normalize_and_deduplicate": normalize_and_deduplicate,
        "filter_relevant_postings": filter_relevant_postings,
        "broaden_search": broaden_search,
        "prepare_analysis_batches": prepare_analysis_batches,
        "analyze_postings": analyze_postings,
        "merge_and_calculate_metrics": merge_and_calculate_metrics,
        "generate_structured_market_brief": generate_structured_market_brief,
        "validate_and_export": validate_and_export,
    }


def route_after_validation(state: MarketScoutState) -> Literal["clarify", "plan", "end_terminal"]:
    """Conditional edge: route clear requests to planning, ambiguous ones to clarification."""
    if state.get("execution_status") in {"failed", "cancelled"}:
        return "end_terminal"
    if state.get("is_request_clear"):
        return "plan"
    return "clarify"


def route_after_clarification(state: MarketScoutState) -> Literal["merge", "end_terminal"]:
    """Conditional edge: cancel gracefully if user aborted during clarification interrupt."""
    if state.get("execution_status") == "cancelled":
        return "end_terminal"
    return "merge"


def route_plan_approval(state: MarketScoutState) -> Literal["review", "validate_plan", "end_terminal"]:
    """Conditional edge: optionally pause for search plan approval when enabled."""
    if state.get("execution_status") == "failed":
        return "end_terminal"
    if state.get("plan_approval_enabled", False):
        return "review"
    return "validate_plan"


def route_after_plan_validation(state: MarketScoutState) -> Literal["search", "end_terminal"]:
    """Conditional edge: stop cleanly if plan validation failed or user cancelled."""
    if state.get("execution_status") in {"failed", "cancelled"} or not state.get("plan_approved"):
        return "end_terminal"
    return "search"


def route_search_agent_tools(
    state: MarketScoutState,
    *,
    per_run_tool_call_limit: int = 6,
) -> Literal["tools", "normalize"]:
    """Conditional edge: invoke Jobs API tool if the last AI message requested tool calls within budget."""
    if state.get("fatal_provider_error"):
        return "normalize"
    if int(state.get("tool_calls_used", 0)) >= per_run_tool_call_limit:
        return "normalize"
    messages = state.get("tool_messages") or []
    if messages:
        last_msg = messages[-1]
        if getattr(last_msg, "tool_calls", None):
            return "tools"
    return "normalize"


def route_posting_sufficiency(
    state: MarketScoutState,
    *,
    per_run_tool_call_limit: int = 6,
    quota_tracker: QuotaTracker | None = None,
) -> Literal["broaden", "batch"]:
    """Conditional edge: broaden search if relevant postings are below threshold and retries/budget remain."""
    if state.get("fatal_provider_error"):
        return "batch"
    if int(state.get("tool_calls_used", 0)) >= per_run_tool_call_limit:
        return "batch"
    if quota_tracker is not None and quota_tracker.remaining_budget <= 0:
        return "batch"

    plan = state.get("search_plan")
    min_threshold = plan.minimum_relevant_posting_threshold if isinstance(plan, SearchPlan) else 30
    max_retries = min(plan.max_search_retries if isinstance(plan, SearchPlan) else 2, 2)
    relevant_count = len(state.get("relevant_postings") or [])
    retries_used = int(state.get("search_retry_count", 0))

    if relevant_count < min_threshold and retries_used < max_retries:
        return "broaden"
    return "batch"
