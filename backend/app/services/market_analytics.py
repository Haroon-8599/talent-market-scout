"""Deterministic batch partitioning, skill normalization, NumPy compensation analytics, confidence scoring, and hiring outlook heuristics."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
import math
import re
from typing import Any

import numpy as np

from app.schemas.agent import SearchPlan
from app.schemas.brief import (
    AnalysisCoverage,
    CompensationMetrics,
    ComputedMarketMetrics,
    ConfidenceAssessment,
    ConfidenceTag,
    DemandMetrics,
    EmployerCount,
    EvidenceSource,
    HiringOutlookAssessment,
    HiringOutlookCategory,
    PostingSkillExtraction,
    RecencyCounts,
    SkillCategory,
    SkillCoverageStatus,
    SkillsMetrics,
    SkillStat,
    TitleCount,
)
from app.schemas.jobs import JobPosting

# Salary conversion multipliers to normalize valid compensation into annual figures.
_PERIOD_MULTIPLIERS: dict[str, float] = {
    "annual": 1.0,
    "monthly": 12.0,
    "weekly": 52.0,
    "hourly": 40.0 * 52.0,  # 40 hours/week * 52 weeks/year = 2,080 hours/year
}

# Canonical skill mapping (lowercase alias -> canonical display name).
_SKILL_ALIASES: dict[str, str] = {
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "psql": "PostgreSQL",
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ecmascript": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "k8s": "Kubernetes",
    "kubernetes": "Kubernetes",
    "amazon web services": "AWS",
    "aws": "AWS",
    "react.js": "React",
    "reactjs": "React",
    "react": "React",
    "node.js": "Node.js",
    "nodejs": "Node.js",
    "node": "Node.js",
    "google cloud platform": "GCP",
    "google cloud": "GCP",
    "gcp": "GCP",
    "microsoft azure": "Azure",
    "azure": "Azure",
    "powerbi": "Power BI",
    "power bi": "Power BI",
    "py": "Python",
    "python3": "Python",
    "python": "Python",
    "ci/cd": "CI/CD",
    "cicd": "CI/CD",
    "ci / cd": "CI/CD",
    "continuous integration and continuous delivery": "CI/CD",
    "continuous integration": "CI/CD",
    "continuous delivery": "CI/CD",
    "sql": "SQL",
    "structured query language": "SQL",
    "mysql": "MySQL",
    "react native": "React Native",
    "react-native": "React Native",
    "elt": "ELT",
    "nosql": "NoSQL",
    "mongodb": "MongoDB",
    "mongo": "MongoDB",
    "ml": "Machine Learning",
    "machine learning": "Machine Learning",
    "dl": "Deep Learning",
    "deep learning": "Deep Learning",
    "nlp": "NLP",
    "natural language processing": "NLP",
    "genai": "Generative AI",
    "generative ai": "Generative AI",
    "llm": "LLMs",
    "llms": "LLMs",
    "large language models": "LLMs",
    "pytorch": "PyTorch",
    "tf": "TensorFlow",
    "tensorflow": "TensorFlow",
    "scikit-learn": "Scikit-learn",
    "sklearn": "Scikit-learn",
    "spark": "Apache Spark",
    "apache spark": "Apache Spark",
    "pyspark": "PySpark",
    "airflow": "Apache Airflow",
    "apache airflow": "Apache Airflow",
    "dbt": "dbt",
    "snowflake": "Snowflake",
    "bigquery": "BigQuery",
    "tableau": "Tableau",
    "excel": "Excel",
    "ms excel": "Excel",
    "microsoft excel": "Excel",
    "docker": "Docker",
    "terraform": "Terraform",
    "fastapi": "FastAPI",
    "django": "Django",
    "flask": "Flask",
    "java": "Java",
    "golang": "Go",
    "go": "Go",
    "c++": "C++",
    "cpp": "C++",
    "c#": "C#",
    "csharp": "C#",
    "git": "Git",
    "github": "GitHub",
    "linux": "Linux",
    "rest": "REST APIs",
    "rest api": "REST APIs",
    "rest apis": "REST APIs",
    "graphql": "GraphQL",
    "redis": "Redis",
    "kafka": "Apache Kafka",
    "apache kafka": "Apache Kafka",
    "pandas": "Pandas",
    "numpy": "NumPy",
    "r": "R",
    "etl": "ETL",
    "data modeling": "Data Modeling",
    "statistics": "Statistics",
    "a/b testing": "A/B Testing",
    "ab testing": "A/B Testing",
}

_GENERIC_NON_SKILL_TERMS: frozenset[str] = frozenset(
    {
        "coding",
        "documentation",
        "ai-assisted approaches",
        "ai assisted approaches",
        "database platform engineering",
        "data platform engineering",
        "software development",
        "application development",
        "problem solving",
        "problem-solving",
        "communication",
        "communication skills",
        "verbal communication",
        "written communication",
        "teamwork",
        "collaboration",
        "leadership",
        "agile methodology",
        "programming",
        "debugging",
        "technical documentation",
        "troubleshooting",
        "time management",
        "stakeholder management",
    }
)

_SOFT_SKILL_CANONICALS: frozenset[str] = frozenset(
    {
        "communication",
        "communication skills",
        "teamwork",
        "collaboration",
        "leadership",
        "stakeholder management",
        "mentoring",
        "presentation skills",
    }
)

_CANONICAL_TO_ALIASES: dict[str, set[str]] = defaultdict(set)
for _alias, _canon in _SKILL_ALIASES.items():
    _CANONICAL_TO_ALIASES[_canon.lower()].add(_alias)
    _CANONICAL_TO_ALIASES[_canon.lower()].add(_canon.lower())


def estimate_posting_tokens(posting: JobPosting | dict[str, Any]) -> int:
    """Estimate token count for a single posting (~4 chars per token plus framing overhead)."""
    if isinstance(posting, JobPosting):
        title = posting.title
        desc = posting.description or ""
        employer = posting.employer or ""
    else:
        title = str(posting.get("title") or "")
        desc = str(posting.get("description") or "")
        employer = str(posting.get("employer") or "")
    char_count = len(title) + len(desc) + len(employer) + 120
    return max(40, math.ceil(char_count / 4))


def create_analysis_batches(
    postings: list[JobPosting | dict[str, Any]],
    *,
    batch_size: int = 30,
    max_estimated_tokens: int = 16000,
) -> list[list[JobPosting]]:
    """Partition postings sequentially by both max posting count and estimated token budget."""
    normalized = [
        p if isinstance(p, JobPosting) else JobPosting.model_validate(p)
        for p in postings
    ]
    if not normalized:
        return []

    max_count = max(1, batch_size)
    token_cap = max(500, max_estimated_tokens)

    batches: list[list[JobPosting]] = []
    current_batch: list[JobPosting] = []
    current_tokens = 0

    for posting in normalized:
        est = estimate_posting_tokens(posting)
        would_exceed_count = len(current_batch) >= max_count
        would_exceed_tokens = current_batch and (current_tokens + est > token_cap)
        if would_exceed_count or would_exceed_tokens:
            batches.append(current_batch)
            current_batch = []
            current_tokens = 0
        current_batch.append(posting)
        current_tokens += est

    if current_batch:
        batches.append(current_batch)

    return batches


def normalize_skill_name(raw_skill: str) -> str:
    """Normalize equivalent skill aliases into canonical names."""
    cleaned = re.sub(r"\s+", " ", raw_skill.strip())
    if not cleaned:
        return ""
    lower = cleaned.lower()
    if lower in _SKILL_ALIASES:
        return _SKILL_ALIASES[lower]
    stripped_dots = re.sub(r"[.]+$", "", lower)
    if stripped_dots in _SKILL_ALIASES:
        return _SKILL_ALIASES[stripped_dots]
    return cleaned


def _alias_in_text(alias: str, text_lower: str) -> bool:
    escaped = re.escape(alias.lower())
    pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
    return re.search(pattern, text_lower) is not None


def verify_skill_evidence(raw_or_canonical: str, posting: JobPosting) -> tuple[bool, EvidenceSource]:
    """Verify an extracted skill against title and description separately."""
    title_text = (posting.title or "").lower()
    desc_text = (posting.description or "").lower()
    if not (title_text.strip() or desc_text.strip()):
        return False, "unknown"

    canonical = normalize_skill_name(raw_or_canonical)
    candidates = {raw_or_canonical.strip().lower(), canonical.lower()}
    candidates |= _CANONICAL_TO_ALIASES.get(canonical.lower(), set())

    in_title = any(_alias_in_text(cand, title_text) for cand in candidates if cand)
    in_desc = any(_alias_in_text(cand, desc_text) for cand in candidates if cand)
    if in_title and in_desc:
        return True, "both"
    if in_desc:
        return True, "description"
    if in_title:
        return True, "title"
    return False, "unknown"


def verify_skill_supported_in_posting(raw_or_canonical: str, posting: JobPosting) -> bool:
    """Verify an extracted skill (or one of its known aliases) appears in posting text."""
    supported, _ = verify_skill_evidence(raw_or_canonical, posting)
    return supported


def _classify_skill_category(raw_or_canonical: str, declared: SkillCategory | None = None) -> tuple[SkillCategory, bool]:
    """Classify skill category and return (category, is_generic_noise)."""
    cleaned = re.sub(r"\s+", " ", raw_or_canonical.strip().lower())
    if not cleaned:
        return "responsibility", True
    if cleaned in _SOFT_SKILL_CANONICALS or declared == "soft":
        return "soft", False
    if cleaned in _GENERIC_NON_SKILL_TERMS or declared == "responsibility":
        return "responsibility", True
    if declared in {"technical", "domain"}:
        return declared, False
    return "technical", False


def _parse_posting_datetime(value: datetime | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    try:
        normalized = text.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _compute_confidence(
    *,
    supporting_count: int,
    quality_ok: bool,
    severe_quality_issue: bool = False,
) -> ConfidenceTag:
    if severe_quality_issue or supporting_count < 20:
        return "Low"
    if supporting_count >= 50 and quality_ok:
        return "High"
    return "Medium"


def _compute_demand_metrics(
    postings: list[JobPosting],
    *,
    analyzed_count: int,
    retrieved_count: int,
    unique_count: int,
    provider_reported_total: int | None,
    reference_time: datetime,
) -> DemandMetrics:
    relevant_count = len(postings)
    desc_count = sum(1 for p in postings if p.description and p.description.strip())
    desc_rate = round(desc_count / relevant_count, 4) if relevant_count > 0 else 0.0

    employer_counter: Counter[str] = Counter()
    title_counter: Counter[str] = Counter()
    recency = RecencyCounts()

    for p in postings:
        if p.employer and p.employer.strip() and p.employer.strip().lower() != "unknown":
            employer_counter[p.employer.strip()] += 1
        title_counter[re.sub(r"\s+", " ", p.title.strip())] += 1

        dt = _parse_posting_datetime(p.posting_date)
        if dt is None:
            recency.unknown_date_count += 1
        else:
            age_days = max(0.0, (reference_time - dt).total_seconds() / 86400.0)
            if age_days <= 7.0:
                recency.last_7_days += 1
            if age_days <= 14.0:
                recency.last_14_days += 1
            if age_days <= 30.0:
                recency.last_30_days += 1
            else:
                recency.older_than_30_days += 1

    top_employers = [
        EmployerCount(
            employer=emp,
            count=cnt,
            share_percent=round((cnt / relevant_count) * 100.0, 2) if relevant_count else 0.0,
        )
        for emp, cnt in employer_counter.most_common(10)
    ]

    top_titles = [
        TitleCount(
            title=title,
            count=cnt,
            share_percent=round((cnt / relevant_count) * 100.0, 2) if relevant_count else 0.0,
        )
        for title, cnt in title_counter.most_common(10)
    ]

    return DemandMetrics(
        provider_reported_total=provider_reported_total,
        retrieved_count=retrieved_count,
        unique_count=unique_count,
        relevant_count=relevant_count,
        analyzed_count=analyzed_count,
        description_coverage_count=desc_count,
        description_coverage_rate=desc_rate,
        unique_employers_count=len(employer_counter),
        top_hiring_employers=top_employers,
        posting_recency=recency,
        title_distribution=top_titles,
    )


def _normalize_annual_salary(
    posting: JobPosting,
    *,
    target_currency: str,
) -> tuple[float | None, str | None]:
    """Return (annual_representative_salary, exclusion_reason)."""
    raw_min = posting.salary_min
    raw_max = posting.salary_max
    if raw_min is None and raw_max is None:
        return None, "missing"

    for val in (raw_min, raw_max):
        if val is not None and (not math.isfinite(float(val)) or float(val) <= 0.0):
            return None, "invalid"

    if raw_min is not None and raw_max is not None and float(raw_min) > float(raw_max):
        return None, "invalid"

    if posting.salary_prediction_status == "unknown":
        return None, "unknown_provenance"

    if posting.salary_currency and posting.salary_currency.upper() != target_currency.upper():
        return None, "incompatible_currency"

    multiplier = _PERIOD_MULTIPLIERS.get(posting.salary_period)
    if multiplier is None:
        return None, "unknown_period"

    if raw_min is not None and raw_max is not None:
        representative = ((float(raw_min) + float(raw_max)) / 2.0) * multiplier
    elif raw_min is not None:
        representative = float(raw_min) * multiplier
    else:
        assert raw_max is not None
        representative = float(raw_max) * multiplier

    return round(representative, 2), None


def _compute_compensation_metrics(
    postings: list[JobPosting],
    *,
    target_currency: str,
) -> CompensationMetrics:
    disclosed_values: list[float] = []
    predicted_values: list[float] = []
    disclosed_any_currency_count = 0
    missing_count = 0
    incompatible_currency_count = 0
    unknown_period_count = 0
    unknown_provenance_count = 0
    invalid_count = 0

    for p in postings:
        has_valid_bounds = (
            (p.salary_min is not None and math.isfinite(float(p.salary_min)) and p.salary_min > 0)
            or (p.salary_max is not None and math.isfinite(float(p.salary_max)) and p.salary_max > 0)
        )
        inverted_bounds = (
            p.salary_min is not None
            and p.salary_max is not None
            and float(p.salary_min) > float(p.salary_max)
        )
        if has_valid_bounds and not inverted_bounds and p.salary_prediction_status == "explicit":
            disclosed_any_currency_count += 1

        annual_val, reason = _normalize_annual_salary(p, target_currency=target_currency)
        if reason == "missing":
            missing_count += 1
            continue
        if reason == "invalid":
            invalid_count += 1
            continue
        if reason == "unknown_provenance":
            unknown_provenance_count += 1
            continue
        if reason == "incompatible_currency":
            incompatible_currency_count += 1
            continue
        if reason == "unknown_period":
            unknown_period_count += 1
            continue

        assert annual_val is not None
        if p.salary_prediction_status == "predicted":
            predicted_values.append(annual_val)
        else:
            disclosed_values.append(annual_val)

    relevant_count = len(postings)
    valid_count = len(disclosed_values)
    # Salary disclosure rate is computed independently of currency conversion eligibility.
    disclosure_rate = round(disclosed_any_currency_count / relevant_count, 4) if relevant_count > 0 else 0.0
    norm_coverage = round(valid_count / disclosed_any_currency_count, 4) if disclosed_any_currency_count > 0 else 0.0

    conversion_assumptions = [
        "All valid salaries are normalized to an annual period in the target currency.",
        "Conversion factors applied strictly from known provider period metadata: annual=1x, monthly=12x (12 months/year), weekly=52x (52 weeks/year), hourly=2080x (40 hours/week * 52 weeks/year).",
        "When both salary_min and salary_max exist, the representative value is the midpoint (min + max) / 2; single-bound postings use the reported bound. Percentiles use NumPy linear interpolation.",
        "Provider-predicted salaries (salary_is_predicted=1), unknown-provenance salaries, invalid bounds, and missing salaries are excluded from primary disclosed-salary statistics.",
        "Salary disclosure rate measures explicitly employer-disclosed salaries across relevant postings independently of currency conversion eligibility.",
    ]

    limitations: list[str] = []
    if incompatible_currency_count > 0:
        limitations.append(
            f"Excluded {incompatible_currency_count} posting(s) with non-{target_currency} currency because verified FX conversion is unavailable."
        )
    if unknown_period_count > 0:
        limitations.append(
            f"Excluded {unknown_period_count} posting(s) with unknown salary period metadata rather than guessing period from magnitude."
        )
    if unknown_provenance_count > 0:
        limitations.append(
            f"Excluded {unknown_provenance_count} salary record(s) whose employer-disclosed vs. predicted provenance could not be verified."
        )
    if invalid_count > 0:
        limitations.append(
            f"Excluded {invalid_count} posting(s) with non-positive, non-finite, or inverted (min > max) salary bounds."
        )
    if predicted_values:
        limitations.append(
            f"Excluded {len(predicted_values)} provider-predicted salary record(s) from primary disclosed compensation statistics."
        )

    limited_label: str | None = None
    if valid_count == 0:
        limitations.append(
            f"No valid employer-disclosed {target_currency} salary samples were available; salary statistics and recommendations are unavailable."
        )
    elif valid_count < 5:
        limited_label = f"Observed Median — Limited Sample (n={valid_count})"
        limitations.append(
            f"Only {valid_count} valid employer-disclosed {target_currency} sample(s) found (< 5 application minimum); observed median is for reference only and no salary band recommendation is generated."
        )
    else:
        limitations.append(
            "Five disclosed samples represent the minimum application threshold to report percentiles, not statistical market representativeness."
        )

    predicted_median: float | None = None
    if predicted_values:
        predicted_median = round(float(np.percentile(np.array(predicted_values, dtype=float), 50)), 2)

    if valid_count == 0:
        return CompensationMetrics(
            target_currency=target_currency,
            disclosed_salary_count=disclosed_any_currency_count,
            valid_salary_sample_count=0,
            salary_disclosure_rate=disclosure_rate,
            normalization_coverage=norm_coverage,
            predicted_salary_excluded_count=len(predicted_values),
            predicted_median_annual=predicted_median,
            excluded_incompatible_currency_count=incompatible_currency_count,
            excluded_unknown_period_count=unknown_period_count,
            unknown_provenance_excluded_count=unknown_provenance_count,
            invalid_salary_excluded_count=invalid_count,
            missing_salary_count=missing_count,
            wide_range_warning=False,
            limited_sample_label=None,
            salary_recommendation_available=False,
            conversion_assumptions=conversion_assumptions,
            limitations=limitations,
        )

    arr = np.array(disclosed_values, dtype=float)
    p25 = round(float(np.percentile(arr, 25)), 2)
    median = round(float(np.percentile(arr, 50)), 2)
    p75 = round(float(np.percentile(arr, 75)), 2)
    min_val = round(float(np.min(arr)), 2)
    max_val = round(float(np.max(arr)), 2)

    wide_range = (min_val > 0 and max_val / min_val >= 5.0) or (
        p25 > 0 and p75 / p25 >= 3.0
    )
    if wide_range:
        limitations.append(
            f"Wide salary dispersion observed ({target_currency} {min_val:,.0f} to {max_val:,.0f}); review middle 50% range alongside posting-level roles."
        )

    return CompensationMetrics(
        target_currency=target_currency,
        disclosed_salary_count=disclosed_any_currency_count,
        valid_salary_sample_count=valid_count,
        salary_disclosure_rate=disclosure_rate,
        normalization_coverage=norm_coverage,
        median_annual=median,
        p25_annual=p25,
        p75_annual=p75,
        middle_50_range=(p25, p75),
        min_annual=min_val,
        max_annual=max_val,
        predicted_salary_excluded_count=len(predicted_values),
        predicted_median_annual=predicted_median,
        excluded_incompatible_currency_count=incompatible_currency_count,
        excluded_unknown_period_count=unknown_period_count,
        unknown_provenance_excluded_count=unknown_provenance_count,
        invalid_salary_excluded_count=invalid_count,
        missing_salary_count=missing_count,
        wide_range_warning=wide_range,
        limited_sample_label=limited_label,
        salary_recommendation_available=valid_count >= 5,
        conversion_assumptions=conversion_assumptions,
        limitations=limitations,
    )


def _compute_skills_metrics(
    postings: list[JobPosting],
    extractions: list[PostingSkillExtraction],
    *,
    description_coverage_rate: float,
    batch_success_rate: float,
    analyzed_posting_count: int | None = None,
) -> SkillsMetrics:
    posting_by_id = {p.provider_job_id: p for p in postings}
    extraction_by_id: dict[str, PostingSkillExtraction] = {}
    for item in extractions:
        if item.provider_job_id in posting_by_id and item.provider_job_id not in extraction_by_id:
            extraction_by_id[item.provider_job_id] = item

    skill_postings: dict[str, set[str]] = defaultdict(set)
    required_postings: dict[str, set[str]] = defaultdict(set)
    preferred_postings: dict[str, set[str]] = defaultdict(set)
    mentioned_postings: dict[str, set[str]] = defaultdict(set)
    desc_backed_postings: dict[str, set[str]] = defaultdict(set)
    title_only_postings: dict[str, set[str]] = defaultdict(set)
    skill_categories: dict[str, SkillCategory] = {}
    filtered_generic_terms = 0
    coverage_counts: Counter[SkillCoverageStatus] = Counter()

    analyzed_with_desc = 0
    for pid, posting in posting_by_id.items():
        extraction = extraction_by_id.get(pid)
        if extraction is None:
            coverage_counts["extraction_failed"] += 1
            continue

        desc_text = (posting.description or "").strip()
        if desc_text:
            analyzed_with_desc += 1

        raw_candidates: list[tuple[str, str, SkillCategory | None]] = []
        if extraction.skill_mentions:
            for m in extraction.skill_mentions:
                raw_candidates.append((m.raw_term, m.requirement_level, m.category))
        for raw in extraction.required_skills:
            raw_candidates.append((raw, "required", None))
        for raw in extraction.preferred_skills:
            raw_candidates.append((raw, "preferred", None))
        for raw in extraction.general_skills:
            raw_candidates.append((raw, "mentioned", None))

        seen_in_posting: set[str] = set()
        for raw, req_level, declared_cat in raw_candidates:
            supported, ev_source = verify_skill_evidence(raw, posting)
            if not supported:
                continue
            canon = normalize_skill_name(raw)
            if not canon:
                continue
            cat, is_generic_noise = _classify_skill_category(canon, declared_cat)
            if is_generic_noise:
                filtered_generic_terms += 1
                continue

            seen_in_posting.add(canon)
            if canon not in skill_categories or skill_categories[canon] == "soft":
                skill_categories[canon] = cat

            if ev_source == "title":
                title_only_postings[canon].add(pid)
                mentioned_postings[canon].add(pid)
            else:
                desc_backed_postings[canon].add(pid)
                title_only_postings[canon].discard(pid)
                if req_level == "required":
                    required_postings[canon].add(pid)
                elif req_level == "preferred":
                    preferred_postings[canon].add(pid)
                else:
                    mentioned_postings[canon].add(pid)

        for canon in seen_in_posting:
            skill_postings[canon].add(pid)

        has_tech_domain = any(skill_categories.get(c) in {"technical", "domain"} for c in seen_in_posting)
        if has_tech_domain or seen_in_posting:
            coverage_counts["skills_extracted"] += 1
        elif not desc_text:
            coverage_counts["missing_description"] += 1
        elif len(desc_text) < 60:
            coverage_counts["insufficient_text"] += 1
        else:
            coverage_counts["no_explicit_skills_detected"] += 1

    denominator = (
        analyzed_posting_count
        if analyzed_posting_count and analyzed_posting_count > 0
        else (len(extraction_by_id) if extraction_by_id else len(postings))
    )

    tech_stats: list[SkillStat] = []
    soft_stats: list[SkillStat] = []
    for canon, pids in skill_postings.items():
        freq = len(pids)
        pct = round((freq / denominator) * 100.0, 2) if denominator > 0 else 0.0
        desc_backed_n = len(desc_backed_postings[canon])
        conf = _compute_confidence(
            supporting_count=freq,
            quality_ok=(description_coverage_rate >= 0.70 and batch_success_rate >= 0.80 and desc_backed_n > 0),
            severe_quality_issue=(description_coverage_rate < 0.30 or batch_success_rate < 0.50),
        )
        unc_note = (
            f"Confirmed in {freq} posting(s); market prevalence estimate has wider uncertainty below 20 occurrences."
            if freq < 20
            else None
        )
        stat = SkillStat(
            skill_name=canon,
            category=skill_categories.get(canon, "technical"),
            frequency=freq,
            percentage=pct,
            supporting_posting_ids=sorted(pids),
            required_count=len(required_postings[canon]),
            preferred_count=len(preferred_postings[canon]),
            mentioned_count=len(mentioned_postings[canon]),
            description_evidence_count=desc_backed_n,
            title_only_count=len(title_only_postings[canon]),
            confidence=conf,
            prevalence_uncertainty_note=unc_note,
        )
        if stat.category == "soft":
            soft_stats.append(stat)
        else:
            tech_stats.append(stat)

    tech_stats.sort(key=lambda s: (-s.frequency, s.skill_name.lower()))
    soft_stats.sort(key=lambda s: (-s.frequency, s.skill_name.lower()))
    return SkillsMetrics(
        total_postings_evaluated=len(postings),
        postings_with_descriptions_analyzed=analyzed_with_desc,
        unique_skills_count=len(tech_stats),
        filtered_generic_terms_count=filtered_generic_terms,
        coverage_breakdown=dict(coverage_counts),
        top_skills=tech_stats,
        soft_skills=soft_stats,
    )


def _compute_hiring_outlook(
    *,
    demand: DemandMetrics,
    plan: SearchPlan,
) -> HiringOutlookAssessment:
    relevant = demand.relevant_count
    min_threshold = plan.minimum_relevant_posting_threshold

    if relevant == 0:
        return HiringOutlookAssessment(
            category="Competitive",
            is_provisional=True,
            reason_summary=(
                "Provisional assessment: zero relevant postings were retrieved, so hiring conditions cannot be inferred."
            ),
            uncertainty_note=(
                "Zero retrieved postings do not indicate favourable hiring conditions; candidate supply and time-to-hire cannot be determined from job postings alone."
            ),
            signals={
                "relevant_count": 0,
                "unique_employers_count": 0,
                "last_7_days_share": 0.0,
                "top_employer_share": 0.0,
                "specialized_seniority": bool(plan.seniority),
            },
        )

    is_provisional = relevant < min_threshold
    recent_7_share = demand.posting_recency.last_7_days / relevant
    employer_breadth = demand.unique_employers_count
    top_emp_share = (
        demand.top_hiring_employers[0].share_percent / 100.0
        if demand.top_hiring_employers
        else 0.0
    )
    senior_specialized = bool(
        plan.seniority and plan.seniority.strip().lower() in {"senior", "staff", "lead", "principal"}
    )

    score = 0
    if employer_breadth >= 15:
        score += 2
    elif employer_breadth >= 6:
        score += 1
    if relevant >= 50:
        score += 1
    if recent_7_share >= 0.40 or demand.posting_recency.last_7_days >= 15:
        score += 1
    if senior_specialized:
        score += 1
    if plan.work_mode == "onsite":
        score += 1

    if relevant < 20 and score < 2:
        category: HiringOutlookCategory = "Competitive"
        reason = (
            f"Provisional Competitive demand profile: only {relevant} relevant postings across {employer_breadth} employers were retrieved, which is too sparse to infer low competition."
        )
    elif score >= 5:
        category = "Hard to fill"
        reason = (
            f"The demand-side hiring outlook is classified as Hard to fill based on broad employer activity ({employer_breadth} active employers across {relevant} relevant postings), high posting velocity, and specialized scope."
        )
    elif score >= 2:
        category = "Competitive"
        reason = (
            f"The demand-side hiring outlook is classified as Competitive based on moderate-to-active employer breadth ({employer_breadth} employers across {relevant} relevant postings)."
        )
    else:
        category = "Favourable"
        reason = (
            f"The demand-side hiring outlook is classified as Favourable based on contained employer competition ({employer_breadth} employers across {relevant} relevant postings)."
        )

    if is_provisional and not reason.startswith("Provisional"):
        reason = f"Provisional assessment ({relevant}/{min_threshold} minimum postings): {reason}"

    uncertainty = (
        "Demand-side heuristic based solely on active job postings; candidate supply, interview funnels, and actual time-to-hire are unmeasured."
    )
    if is_provisional:
        uncertainty = (
            f"Low reliability due to small sample ({relevant} postings vs {min_threshold} threshold). " + uncertainty
        )

    return HiringOutlookAssessment(
        category=category,
        is_provisional=is_provisional,
        reason_summary=reason,
        uncertainty_note=uncertainty,
        signals={
            "relevant_count": relevant,
            "unique_employers_count": employer_breadth,
            "last_7_days": demand.posting_recency.last_7_days,
            "last_7_days_share": round(recent_7_share, 4),
            "top_employer_share": round(top_emp_share, 4),
            "specialized_seniority": senior_specialized,
            "demand_score": score,
        },
    )


def compute_market_metrics(
    *,
    postings: list[JobPosting],
    extractions: list[PostingSkillExtraction],
    analysis_coverage: AnalysisCoverage,
    plan: SearchPlan,
    retrieved_count: int,
    unique_count: int,
    provider_reported_total: int | None,
    reference_time: datetime | None = None,
) -> ComputedMarketMetrics:
    """Compute all deterministic Phase 4 market metrics from merged postings and batch extractions."""
    now = reference_time or datetime.now(timezone.utc)

    demand = _compute_demand_metrics(
        postings,
        analyzed_count=analysis_coverage.analyzed_posting_count,
        retrieved_count=retrieved_count,
        unique_count=unique_count,
        provider_reported_total=provider_reported_total,
        reference_time=now,
    )
    compensation = _compute_compensation_metrics(
        postings,
        target_currency=plan.currency,
    )
    skills = _compute_skills_metrics(
        postings,
        extractions,
        description_coverage_rate=demand.description_coverage_rate,
        batch_success_rate=analysis_coverage.batch_success_rate,
        analyzed_posting_count=analysis_coverage.analyzed_posting_count,
    )

    demand_conf = _compute_confidence(
        supporting_count=demand.relevant_count,
        quality_ok=(analysis_coverage.batch_success_rate >= 0.80),
        severe_quality_issue=(demand.relevant_count == 0 or analysis_coverage.batch_success_rate < 0.50),
    )
    comp_conf = _compute_confidence(
        supporting_count=compensation.valid_salary_sample_count,
        quality_ok=(compensation.salary_disclosure_rate >= 0.30 and compensation.valid_salary_sample_count >= 20),
        severe_quality_issue=(compensation.salary_disclosure_rate < 0.15 or compensation.valid_salary_sample_count < 20),
    )
    skills_conf = _compute_confidence(
        supporting_count=skills.postings_with_descriptions_analyzed,
        quality_ok=(demand.description_coverage_rate >= 0.70 and analysis_coverage.batch_success_rate >= 0.80),
        severe_quality_issue=(demand.description_coverage_rate < 0.40 or analysis_coverage.batch_success_rate < 0.50),
    )

    outlook = _compute_hiring_outlook(demand=demand, plan=plan)
    if outlook.is_provisional or demand.relevant_count < 20 or analysis_coverage.batch_success_rate < 0.50:
        outlook_conf: ConfidenceTag = "Low"
    elif demand.relevant_count >= 50 and demand.unique_employers_count >= 10 and analysis_coverage.batch_success_rate >= 0.80:
        outlook_conf = "High"
    else:
        outlook_conf = "Medium"

    rank = {"Low": 0, "Medium": 1, "High": 2}
    inv_rank = {0: "Low", 1: "Medium", 2: "High"}
    core_min = min(rank[demand_conf], rank[skills_conf], rank[outlook_conf])
    if comp_conf == "Low" and core_min == 2:
        core_min = 1
    overall_conf: ConfidenceTag = inv_rank[core_min]  # type: ignore[assignment]

    confidence = ConfidenceAssessment(
        demand_confidence=demand_conf,
        compensation_confidence=comp_conf,
        skills_confidence=skills_conf,
        hiring_outlook_confidence=outlook_conf,
        overall_confidence=overall_conf,
        methodology_notes=[
            "High confidence: >=50 supporting postings with strong coverage (>=80% batch success; >=30% salary disclosure & >=20 valid disclosed salaries for compensation).",
            "Medium confidence: 20-49 supporting postings or >=50 postings with partial coverage/salary-disclosure limits.",
            "Low confidence: <20 supporting postings or severe coverage gaps (disclosure <15%, valid salary n<20, batch success <50%).",
            "Overall confidence never reads High when compensation confidence is Low; inspect dimension badges separately.",
            "Confidence ratings indicate application evidence quality, not statistical probabilities.",
        ],
    )

    return ComputedMarketMetrics(
        demand=demand,
        compensation=compensation,
        skills=skills,
        confidence=confidence,
        hiring_outlook=outlook,
        analysis_coverage=analysis_coverage,
    )
