"""Conservative posting deduplication and deterministic + bounded LLM relevance filtering."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import logging
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from pydantic import BaseModel

from app.schemas.agent import SearchPlan
from app.schemas.jobs import (
    CompatibilityStatus,
    JobPosting,
    RelevanceClassificationBatch,
)

logger = logging.getLogger(__name__)

_TRACKING_QUERY_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "ref",
    "source",
    "fbclid",
    "gclid",
    "v",
}

_LOCATION_ALIASES: dict[str, set[str]] = {
    "bangalore": {"bangalore", "bengaluru"},
    "bengaluru": {"bangalore", "bengaluru"},
    "mumbai": {"mumbai", "bombay", "navi mumbai", "thane"},
    "delhi": {"delhi", "new delhi", "ncr", "gurgaon", "gurugram", "noida"},
    "new delhi": {"delhi", "new delhi", "ncr", "gurgaon", "gurugram", "noida"},
    "gurgaon": {"gurgaon", "gurugram", "delhi", "ncr"},
    "gurugram": {"gurgaon", "gurugram", "delhi", "ncr"},
    "texas": {"texas", "tx", "austin", "dallas", "houston", "san antonio", "fort worth", "plano", "irving"},
    "california": {"california", "ca", "san francisco", "los angeles", "san jose", "san diego", "palo alto", "mountain view"},
    "new york": {"new york", "ny", "nyc", "manhattan", "brooklyn"},
}

_COUNTRY_WIDE_LOCATIONS = {"us", "usa", "united states", "united states of america", "in", "india"}

_SENIORITY_GROUPS: dict[str, set[str]] = {
    "intern": {"intern", "internship", "trainee"},
    "junior": {"junior", "jr", "entry", "entry-level", "entry level", "fresher", "graduate", "associate"},
    "mid": {"mid", "mid-level", "mid level", "intermediate"},
    "senior": {"senior", "sr", "lead", "staff", "principal"},
    "staff": {"staff", "principal", "distinguished", "architect"},
    "lead": {"lead", "tech lead", "team lead", "senior", "staff", "principal"},
}

_STOPWORDS = {
    "and",
    "or",
    "the",
    "a",
    "an",
    "in",
    "of",
    "for",
    "with",
    "to",
    "at",
    "senior",
    "sr",
    "junior",
    "jr",
    "mid",
    "staff",
    "lead",
    "principal",
    "remote",
    "hybrid",
    "onsite",
    "ii",
    "iii",
    "i",
}

_RELEVANCE_CLASSIFIER_PROMPT = """You are classifying borderline job postings for relevance to a hiring SearchPlan.
For each posting, decide whether its job title (and snippet if available) is compatible with the target role.
Return `role_compatible=True` if it belongs to the same functional discipline, or `role_compatible=False` if it belongs to a clearly different field.
Keep `reason` brief and factual."""


@dataclass
class DeduplicationOutcome:
    """Result of deduplicating raw postings."""

    unique_postings: list[JobPosting]
    fetched_count: int
    duplicate_count: int
    unique_count: int
    duplicate_method_counts: dict[str, int]


@dataclass
class RelevanceOutcome:
    """Result of relevance filtering across unique postings."""

    relevant_postings: list[JobPosting]
    rejected_postings: list[JobPosting]
    rejection_reasons_summary: dict[str, int]
    llm_classified_count: int


def canonicalize_url(url: str | None) -> str | None:
    """Normalize a posting URL by stripping tracking params and fragments."""
    if not url or not url.strip():
        return None
    parsed = urlparse(url.strip())
    if not parsed.scheme or not parsed.netloc:
        return None
    filtered_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in _TRACKING_QUERY_PARAMS
    ]
    cleaned_path = parsed.path.rstrip("/") or "/"
    return urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            cleaned_path,
            "",
            urlencode(sorted(filtered_query)),
            "",
        )
    )


def _conservative_fingerprint(posting: JobPosting) -> str | None:
    """Compute a conservative fingerprint only when employer, location, and description exist.

    Distinct vacancies at the same employer with the same title will NOT collide unless
    their normalized location AND description text also match.
    """
    if not posting.employer or not posting.location or not posting.description:
        return None
    norm_title = re.sub(r"\s+", " ", posting.title.strip().lower())
    norm_employer = re.sub(r"\s+", " ", posting.employer.strip().lower())
    norm_location = re.sub(r"\s+", " ", posting.location.strip().lower())
    norm_desc = re.sub(r"\s+", " ", posting.description.strip().lower())[:240]
    if not (norm_title and norm_employer and norm_location and norm_desc):
        return None
    payload = f"{posting.country}|{norm_title}|{norm_employer}|{norm_location}|{norm_desc}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def deduplicate_postings(
    raw_postings: list[JobPosting | dict[str, Any]],
) -> DeduplicationOutcome:
    """Deduplicate postings by provider ID, canonical URL, and conservative fingerprint."""
    seen_ids: set[tuple[str, str]] = set()
    seen_urls: set[str] = set()
    seen_fingerprints: set[str] = set()

    unique: list[JobPosting] = []
    method_counts: Counter[str] = Counter()
    fetched_count = 0

    for item in raw_postings:
        posting = item if isinstance(item, JobPosting) else JobPosting.model_validate(item)
        fetched_count += 1

        canonical = posting.canonical_url or canonicalize_url(posting.original_url)
        if canonical != posting.canonical_url:
            posting = posting.model_copy(update={"canonical_url": canonical})

        id_key = (posting.source_provider.lower(), posting.provider_job_id)
        if id_key in seen_ids:
            method_counts["provider_id"] += 1
            continue

        if canonical and canonical in seen_urls:
            method_counts["canonical_url"] += 1
            continue

        fingerprint = _conservative_fingerprint(posting)
        if fingerprint and fingerprint in seen_fingerprints:
            method_counts["fingerprint"] += 1
            continue

        seen_ids.add(id_key)
        if canonical:
            seen_urls.add(canonical)
        if fingerprint:
            seen_fingerprints.add(fingerprint)
        unique.append(posting)

    duplicate_count = fetched_count - len(unique)
    return DeduplicationOutcome(
        unique_postings=unique,
        fetched_count=fetched_count,
        duplicate_count=duplicate_count,
        unique_count=len(unique),
        duplicate_method_counts=dict(method_counts),
    )


def _core_tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9+#]{2,}", text.lower())
        if tok not in _STOPWORDS
    }


def _check_role_compatibility(posting: JobPosting, plan: SearchPlan) -> tuple[CompatibilityStatus, str | None]:
    title_lower = posting.title.lower()
    target_phrases = [plan.canonical_role, *plan.relevant_title_variants]
    for phrase in target_phrases:
        p = phrase.strip().lower()
        if p and p in title_lower:
            return "matched", None

    title_tokens = _core_tokens(posting.title)
    target_token_sets = [_core_tokens(phrase) for phrase in target_phrases if _core_tokens(phrase)]

    # If all core tokens of canonical_role or any variant appear in title -> matched
    for tset in target_token_sets:
        if tset and tset.issubset(title_tokens):
            return "matched", None

    # Partial overlap or shared 5-char stem -> borderline (eligible for bounded LLM check)
    all_target_tokens = set().union(*target_token_sets) if target_token_sets else set()
    if title_tokens & all_target_tokens:
        return "unknown", None

    title_stems = {tok[:5] for tok in title_tokens if len(tok) >= 5}
    target_stems = {tok[:5] for tok in all_target_tokens if len(tok) >= 5}
    if title_stems & target_stems:
        return "unknown", None

    # Also check description for canonical role mention before classifying borderline vs mismatch
    if posting.description and plan.canonical_role.lower() in posting.description.lower():
        return "unknown", None

    return "mismatch", f"Role mismatch: '{posting.title}' does not match '{plan.canonical_role}'."


def _check_location_compatibility(
    posting: JobPosting,
    plan: SearchPlan,
) -> tuple[CompatibilityStatus, str | None]:
    if posting.country != plan.country:
        return "mismatch", f"Country mismatch: posting is '{posting.country}', expected '{plan.country}'."

    target_loc = plan.location.strip().lower()
    if not posting.location or not posting.location.strip():
        return "unknown", None

    if target_loc in _COUNTRY_WIDE_LOCATIONS:
        return "matched", None

    posting_loc = posting.location.strip().lower()
    if target_loc in posting_loc or posting_loc in target_loc:
        return "matched", None

    aliases = _LOCATION_ALIASES.get(target_loc, {target_loc})
    if any(re.search(rf"\b{re.escape(alias)}\b", posting_loc) for alias in aliases):
        return "matched", None

    if plan.work_mode == "remote" and "remote" in f"{posting.title} {posting_loc}".lower():
        return "matched", None

    return "mismatch", f"Location mismatch: '{posting.location}' outside '{plan.location}'."


def _detect_seniority_bucket(text: str) -> str | None:
    lower = text.lower()
    if re.search(r"\b(intern|internship|trainee)\b", lower):
        return "intern"
    if re.search(r"\b(junior|jr\.?|entry[- ]level|fresher)\b", lower):
        return "junior"
    if re.search(r"\b(staff|principal|distinguished)\b", lower):
        return "staff"
    if re.search(r"\b(senior|sr\.?|lead)\b", lower):
        return "senior"
    if re.search(r"\b(mid[- ]level|intermediate)\b", lower):
        return "mid"
    return None


def _check_seniority_compatibility(
    posting: JobPosting,
    plan: SearchPlan,
) -> tuple[CompatibilityStatus, str | None]:
    if not plan.seniority:
        return "not_applicable", None

    target_bucket = _detect_seniority_bucket(plan.seniority)
    if not target_bucket:
        return "unknown", None

    posting_bucket = _detect_seniority_bucket(posting.title)
    if posting_bucket is None and posting.description:
        posting_bucket = _detect_seniority_bucket(posting.description[:400])

    if posting_bucket is None:
        return "unknown", None

    if posting_bucket == target_bucket:
        return "matched", None

    # Allow adjacent senior <-> staff/lead unless strictly intern/junior vs senior/staff
    if target_bucket in {"senior", "staff"} and posting_bucket in {"senior", "staff"}:
        return "matched", None

    return "mismatch", f"Seniority mismatch: posting indicates '{posting_bucket}', expected '{plan.seniority}'."


def _detect_work_mode(text: str) -> str | None:
    lower = text.lower()
    if re.search(r"\b(100%\s*remote|fully\s*remote|remote|work\s*from\s*home|wfh)\b", lower):
        if re.search(r"\b(no\s*remote|not\s*remote)\b", lower):
            return "onsite"
        return "remote"
    if re.search(r"\b(hybrid)\b", lower):
        return "hybrid"
    if re.search(r"\b(on-?site|in-?office|100%\s*onsite)\b", lower):
        return "onsite"
    return None


def _check_work_mode_compatibility(
    posting: JobPosting,
    plan: SearchPlan,
) -> tuple[CompatibilityStatus, str | None]:
    if not plan.work_mode:
        return "not_applicable", None

    combined = f"{posting.title} {(posting.description or '')[:500]}"
    detected = _detect_work_mode(combined)
    if detected is None:
        return "unknown", None
    if detected == plan.work_mode:
        return "matched", None
    return "mismatch", f"Work mode mismatch: posting indicates '{detected}', expected '{plan.work_mode}'."


def filter_relevant_postings(
    unique_postings: list[JobPosting],
    plan: SearchPlan,
    *,
    llm_factory: Callable[[], Any] | None = None,
    max_llm_borderline: int = 15,
) -> RelevanceOutcome:
    """Filter unique postings deterministically and classify borderline roles via bounded LLM."""
    evaluated: list[tuple[JobPosting, dict[str, CompatibilityStatus], list[str]]] = []
    borderline_indices: list[int] = []

    for idx, posting in enumerate(unique_postings):
        role_status, role_reason = _check_role_compatibility(posting, plan)
        loc_status, loc_reason = _check_location_compatibility(posting, plan)
        sen_status, sen_reason = _check_seniority_compatibility(posting, plan)
        wm_status, wm_reason = _check_work_mode_compatibility(posting, plan)

        attrs: dict[str, CompatibilityStatus] = {
            "role": role_status,
            "location": loc_status,
            "seniority": sen_status,
            "work_mode": wm_status,
        }
        reasons = [r for r in (role_reason, loc_reason, sen_reason, wm_reason) if r]
        evaluated.append((posting, attrs, reasons))

        if role_status == "unknown" and not reasons:
            borderline_indices.append(idx)

    llm_classified_count = 0
    if borderline_indices and llm_factory is not None:
        batch_indices = borderline_indices[:max_llm_borderline]
        items_payload = [
            {
                "provider_job_id": evaluated[i][0].provider_job_id,
                "title": evaluated[i][0].title,
                "snippet": (evaluated[i][0].description or "")[:200],
            }
            for i in batch_indices
        ]
        try:
            llm = llm_factory()
            structured = llm.with_structured_output(RelevanceClassificationBatch)
            response = structured.invoke(
                [
                    {"role": "system", "content": _RELEVANCE_CLASSIFIER_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            f"Target canonical role: {plan.canonical_role}\n"
                            f"Allowed title variants: {plan.relevant_title_variants}\n"
                            f"Borderline postings: {items_payload}"
                        ),
                    },
                ]
            )
            if not isinstance(response, RelevanceClassificationBatch):
                response = RelevanceClassificationBatch.model_validate(
                    response.model_dump() if isinstance(response, BaseModel) else response
                )
            verdict_by_id = {d.provider_job_id: d for d in response.decisions}
            for i in batch_indices:
                posting, attrs, reasons = evaluated[i]
                verdict = verdict_by_id.get(posting.provider_job_id)
                if verdict is not None:
                    llm_classified_count += 1
                    if verdict.role_compatible:
                        attrs["role"] = "matched"
                    else:
                        attrs["role"] = "mismatch"
                        reasons.append(f"LLM role classification mismatch: {verdict.reason}")
        except Exception as exc:
            logger.warning("Bounded LLM relevance classification skipped due to error: %s", exc)

    relevant: list[JobPosting] = []
    rejected: list[JobPosting] = []
    reason_counts: Counter[str] = Counter()

    for posting, attrs, reasons in evaluated:
        has_mismatch = any(status == "mismatch" for status in attrs.values())
        role_ok = attrs["role"] in {"matched", "unknown"}
        if not has_mismatch and role_ok:
            relevant.append(
                posting.model_copy(
                    update={
                        "relevance_status": "relevant",
                        "relevance_attributes": attrs,
                        "rejection_reasons": [],
                    }
                )
            )
        else:
            if not reasons and attrs["role"] == "mismatch":
                reasons.append("Role mismatch.")
            for reason in reasons:
                bucket = reason.split(":", 1)[0]
                reason_counts[bucket] += 1
            rejected.append(
                posting.model_copy(
                    update={
                        "relevance_status": "rejected",
                        "relevance_attributes": attrs,
                        "rejection_reasons": reasons,
                    }
                )
            )

    return RelevanceOutcome(
        relevant_postings=relevant,
        rejected_postings=rejected,
        rejection_reasons_summary=dict(reason_counts),
        llm_classified_count=llm_classified_count,
    )
