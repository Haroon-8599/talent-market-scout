"""Structured MarketBrief synthesis, numerical/evidence validation, and Markdown export."""

from collections.abc import Callable
import json
import logging
import re
from typing import Any

from pydantic import BaseModel

from app.core.config import Settings
from app.core.logging import redact_text
from app.prompts.analysis_and_brief import MARKET_BRIEF_SYSTEM_PROMPT
from app.schemas.agent import ClarificationTurn, SearchPlan
from app.schemas.brief import (
    BriefHiringOutlook,
    BriefInsight,
    BriefRecommendations,
    BriefRunNotes,
    ComputedMarketMetrics,
    ConfidenceTag,
    EvidenceRecord,
    MarketBrief,
    MarketBriefNarrativeDraft,
    SkillCoverageStatus,
    SkillStat,
)
from app.schemas.jobs import JobPosting

logger = logging.getLogger(__name__)


class BriefValidationError(ValueError):
    """Raised when an LLM brief draft cites unsupported posting IDs or unverified numbers."""


def build_evidence_registry(
    postings: list[JobPosting],
    *,
    skill_stats: list[SkillStat] | None = None,
    extractions: list[dict[str, Any]] | None = None,
) -> list[EvidenceRecord]:
    """Build deterministic evidence records from relevant JobPostings without exposing full descriptions."""
    skills_by_posting: dict[str, list[str]] = {}
    for stat in skill_stats or []:
        for pid in stat.supporting_posting_ids:
            skills_by_posting.setdefault(pid, []).append(stat.skill_name)

    req_by_posting: dict[str, list[str]] = {}
    pref_by_posting: dict[str, list[str]] = {}
    extracted_ids: set[str] = set()
    for ext in extractions or []:
        pid = str(ext.get("provider_job_id") or "")
        if not pid:
            continue
        extracted_ids.add(pid)
        req_by_posting[pid] = list(ext.get("required_skills") or [])
        pref_by_posting[pid] = list(ext.get("preferred_skills") or [])

    records: list[EvidenceRecord] = []
    for p in postings:
        date_str = (
            p.posting_date.isoformat()
            if hasattr(p.posting_date, "isoformat")
            else str(p.posting_date)
            if p.posting_date is not None
            else None
        )
        extracted = list(dict.fromkeys(skills_by_posting.get(p.provider_job_id, [])))
        desc_text = (p.description or "").strip()
        if extractions is not None and p.provider_job_id not in extracted_ids and not extracted:
            cov_status: SkillCoverageStatus = "extraction_failed"
        elif extracted:
            cov_status = "skills_extracted"
        elif not desc_text:
            cov_status = "missing_description"
        elif len(desc_text) < 60:
            cov_status = "insufficient_text"
        else:
            cov_status = "no_explicit_skills_detected"

        truncation_suspected = bool(
            desc_text and (desc_text.endswith("...") or desc_text.endswith("…") or len(desc_text) in {500, 1000})
        )

        records.append(
            EvidenceRecord(
                posting_id=p.provider_job_id,
                title=p.title,
                employer=p.employer,
                location=p.location,
                country=p.country,
                source_url=p.original_url,
                posting_date=date_str,
                salary_min=p.salary_min,
                salary_max=p.salary_max,
                salary_currency=p.salary_currency,
                salary_period=p.salary_period,
                salary_prediction_status=p.salary_prediction_status,
                employment_type=p.employment_type,
                source_provider=p.source_provider,
                extracted_skills=extracted,
                required_skills=req_by_posting.get(p.provider_job_id, []),
                preferred_skills=pref_by_posting.get(p.provider_job_id, []),
                skill_coverage_status=cov_status,
                truncation_suspected=truncation_suspected,
                relevance_attributes=dict(p.relevance_attributes),
            )
        )
    return records


def _collect_allowed_numbers(metrics: ComputedMarketMetrics, plan: SearchPlan) -> set[float]:
    """Collect every legitimate number present in computed metrics and plan constants."""
    allowed: set[float] = {
        0.0,
        1.0,
        2.0,
        7.0,
        12.0,
        14.0,
        20.0,
        25.0,
        30.0,
        40.0,
        50.0,
        52.0,
        75.0,
        100.0,
        2080.0,
        float(plan.date_range_days),
        float(plan.target_posting_count),
        float(plan.minimum_relevant_posting_threshold),
        float(plan.max_search_retries),
    }

    d = metrics.demand
    for val in (
        d.provider_reported_total,
        d.retrieved_count,
        d.unique_count,
        d.relevant_count,
        d.analyzed_count,
        d.description_coverage_count,
        d.description_coverage_rate * 100.0,
        d.unique_employers_count,
        d.posting_recency.last_7_days,
        d.posting_recency.last_14_days,
        d.posting_recency.last_30_days,
        d.posting_recency.older_than_30_days,
        d.posting_recency.unknown_date_count,
    ):
        if val is not None:
            allowed.add(float(val))
    for emp in d.top_hiring_employers:
        allowed.add(float(emp.count))
        allowed.add(float(emp.share_percent))
    for ttl in d.title_distribution:
        allowed.add(float(ttl.count))
        allowed.add(float(ttl.share_percent))

    c = metrics.compensation
    for val in (
        c.disclosed_salary_count,
        c.valid_salary_sample_count,
        c.salary_disclosure_rate * 100.0,
        c.normalization_coverage * 100.0,
        c.median_annual,
        c.p25_annual,
        c.p75_annual,
        c.min_annual,
        c.max_annual,
        c.predicted_salary_excluded_count,
        c.predicted_median_annual,
        c.excluded_incompatible_currency_count,
        c.excluded_unknown_period_count,
        c.unknown_provenance_excluded_count,
        c.invalid_salary_excluded_count,
        c.missing_salary_count,
    ):
        if val is not None:
            allowed.add(float(val))
            if val >= 1000:
                allowed.add(round(float(val) / 1000.0, 2))
            if val >= 100000:
                allowed.add(round(float(val) / 100000.0, 2))

    s = metrics.skills
    allowed.add(float(s.total_postings_evaluated))
    allowed.add(float(s.postings_with_descriptions_analyzed))
    allowed.add(float(s.unique_skills_count))
    for sk in s.top_skills:
        allowed.add(float(sk.frequency))
        allowed.add(float(sk.percentage))
        allowed.add(float(sk.required_count))
        allowed.add(float(sk.preferred_count))

    cov = metrics.analysis_coverage
    allowed.update(
        {
            float(cov.total_relevant_postings),
            float(cov.total_batches),
            float(cov.succeeded_batches),
            float(cov.failed_batches),
            float(cov.analyzed_posting_count),
            float(cov.unanalyzed_posting_count),
            float(cov.extraction_coverage * 100.0),
            float(cov.batch_success_rate * 100.0),
        }
    )
    return allowed


def _is_number_verified(val: float, allowed: set[float]) -> bool:
    for ref in allowed:
        tol = max(1.0, abs(ref) * 0.02)
        if abs(val - ref) <= tol:
            return True
    return False


def _extract_numeric_claims(text: str) -> list[float]:
    # Strip ISO dates / years (e.g. 2026-12-12, 2026) and posting IDs like job-123
    cleaned = re.sub(r"\b20\d{2}(?:-\d{2}-\d{2})?\b", " ", text)
    cleaned = re.sub(r"\b[a-zA-Z]+-\d+\b", " ", cleaned)
    matches = re.findall(r"(?<![a-zA-Z0-9_])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)", cleaned)
    numbers: list[float] = []
    for raw in matches:
        try:
            numbers.append(float(raw.replace(",", "")))
        except ValueError:
            continue
    return numbers


_OUTLOOK_LABELS: dict[str, tuple[str, ...]] = {
    "Favourable": ("favourable", "favorable"),
    "Competitive": ("competitive",),
    "Hard to fill": ("hard to fill", "hard-to-fill"),
}


def validate_narrative_draft(
    draft: MarketBriefNarrativeDraft,
    *,
    metrics: ComputedMarketMetrics,
    plan: SearchPlan,
    valid_posting_ids: set[str],
) -> None:
    """Validate that the LLM draft contains only valid evidence IDs, verified numbers, and consistent outlook prose."""
    allowed_nums = _collect_allowed_numbers(metrics, plan)

    for num in _extract_numeric_claims(draft.summary):
        if not _is_number_verified(num, allowed_nums):
            raise BriefValidationError(
                f"Summary cited unverified numeric claim '{num}' not found in computed metrics."
            )

    expected_outlook = metrics.hiring_outlook.category
    combined_outlook_prose = f"{draft.summary}\n{draft.outlook_one_line_reason}".lower()
    for other_cat, keywords in _OUTLOOK_LABELS.items():
        if other_cat == expected_outlook:
            continue
        for kw in keywords:
            if re.search(rf"\b{re.escape(kw)}\b", combined_outlook_prose):
                raise BriefValidationError(
                    f"Narrative used '{kw}' which contradicts computed hiring outlook '{expected_outlook}'."
                )

    for idx, insight in enumerate(draft.insights, start=1):
        bad_ids = [pid for pid in insight.supporting_posting_ids if pid not in valid_posting_ids]
        if bad_ids:
            raise BriefValidationError(
                f"Insight {idx} cited unsupported posting ID(s): {bad_ids}."
            )
        if valid_posting_ids and not insight.supporting_posting_ids:
            raise BriefValidationError(
                f"Insight {idx} must cite at least one valid supporting posting ID."
            )
        for num in _extract_numeric_claims(insight.finding):
            if not _is_number_verified(num, allowed_nums):
                raise BriefValidationError(
                    f"Insight {idx} cited unverified numeric claim '{num}'."
                )


def _format_salary_band(metrics: ComputedMarketMetrics) -> str:
    c = metrics.compensation
    if c.valid_salary_sample_count == 0 or c.median_annual is None:
        return (
            f"Unavailable: 0 valid employer-disclosed {c.target_currency} "
            "postings available for normalization."
        )
    if not c.salary_recommendation_available or c.p25_annual is None or c.p75_annual is None:
        return (
            f"Unavailable — limited sample ({c.valid_salary_sample_count} valid disclosed {c.target_currency} posting(s); minimum 5 required). "
            f"Observed median {c.target_currency} {c.median_annual:,.0f} is shown for reference only."
        )
    return (
        f"{c.target_currency} {c.p25_annual:,.0f} - {c.p75_annual:,.0f} annual "
        f"(median {c.target_currency} {c.median_annual:,.0f}, n={c.valid_salary_sample_count} disclosed postings; 5-sample minimum met)"
    )


def _category_confidence(category: str, metrics: ComputedMarketMetrics) -> ConfidenceTag:
    if category == "compensation":
        return metrics.confidence.compensation_confidence
    if category == "skills":
        return metrics.confidence.skills_confidence
    return metrics.confidence.demand_confidence


def _build_run_notes(
    *,
    state: dict[str, Any],
    metrics: ComputedMarketMetrics,
) -> BriefRunNotes:
    history = state.get("clarification_history") or []
    questions_asked: list[str] = []
    answers_given: list[dict[str, str]] = []
    for turn in history:
        t = turn if isinstance(turn, ClarificationTurn) else ClarificationTurn.model_validate(turn)
        questions_asked.extend(q.question for q in t.questions)
        if t.answers:
            answers_given.append(t.answers)

    metadata = state.get("tool_execution_metadata") or []
    search_queries: list[dict[str, Any]] = []
    api_errors: list[str] = []
    for entry in metadata:
        if entry.get("node") == "execute_jobs_api_tool":
            if entry.get("status") == "success":
                search_queries.append(
                    {
                        "attempt": entry.get("search_attempt"),
                        "arguments": entry.get("arguments"),
                        "total_available": entry.get("total_available"),
                        "fetched_count": entry.get("fetched_count"),
                    }
                )
            elif entry.get("error"):
                api_errors.append(str(entry["error"]))

    limitations = list(
        dict.fromkeys(
            [
                *metrics.compensation.limitations,
                *(state.get("warnings") or []),
            ]
        )
    )
    if metrics.analysis_coverage.failed_batches > 0:
        limitations.append(
            f"{metrics.analysis_coverage.failed_batches} of {metrics.analysis_coverage.total_batches} "
            "description analysis batch(es) failed; affected postings were excluded from skill counts."
        )

    assumptions = list(
        dict.fromkeys(
            [
                *(state.get("assumptions") or []),
                *metrics.compensation.conversion_assumptions,
                *metrics.confidence.methodology_notes,
            ]
        )
    )

    return BriefRunNotes(
        original_request=str(state.get("original_request") or ""),
        questions_asked=questions_asked,
        answers_given=answers_given,
        search_queries=search_queries,
        search_retries=int(state.get("search_retry_count", 0)),
        search_termination_reason=state.get("search_termination_reason"),
        postings_analysed=metrics.demand.analyzed_count,
        salary_sample_count=metrics.compensation.valid_salary_sample_count,
        assumptions=assumptions,
        api_errors=api_errors,
        data_limitations=limitations,
    )


def _match_skill_for_insight(
    item: Any,
    metrics: ComputedMarketMetrics,
) -> SkillStat | None:
    """Match a skill insight to its exact computed SkillStat."""
    subject = (getattr(item, "subject_skill", None) or "").strip().lower()
    finding_lower = (getattr(item, "finding", "") or "").lower()
    if subject:
        for sk in metrics.skills.top_skills:
            if sk.skill_name.lower() == subject:
                return sk
    for sk in metrics.skills.top_skills:
        if re.search(rf"(?<![a-z0-9]){re.escape(sk.skill_name.lower())}(?![a-z0-9])", finding_lower):
            return sk
    return None


def _resolve_insight_evidence(
    *,
    category: str,
    item: Any,
    metrics: ComputedMarketMetrics,
    postings: list[JobPosting],
    all_ids: list[str],
    target_currency: str,
) -> tuple[ConfidenceTag, int, int, list[str], list[str]]:
    """Return deterministic (confidence, evidence_count, denominator_count, supporting_ids, example_ids)."""
    relevant_count = metrics.demand.relevant_count
    analyzed_count = metrics.demand.analyzed_count or relevant_count

    if category == "skills":
        matched_skill = _match_skill_for_insight(item, metrics)
        if matched_skill is not None:
            ids = list(matched_skill.supporting_posting_ids)
            return (
                matched_skill.confidence,
                matched_skill.frequency,
                relevant_count,
                ids,
                ids[:3],
            )
        # Fallback if insight summarizes top skills collectively
        top_ids = list(
            dict.fromkeys(
                pid
                for sk in metrics.skills.top_skills[:3]
                for pid in sk.supporting_posting_ids
            )
        )
        return (
            metrics.confidence.skills_confidence,
            metrics.skills.postings_with_descriptions_analyzed,
            relevant_count,
            top_ids or all_ids,
            (top_ids or all_ids)[:3],
        )

    if category == "compensation":
        disclosed_ids = [
            p.provider_job_id
            for p in postings
            if ((p.salary_min is not None and p.salary_min > 0) or (p.salary_max is not None and p.salary_max > 0))
            and p.salary_prediction_status != "predicted"
            and (not p.salary_currency or p.salary_currency.upper() == target_currency.upper())
            and p.salary_period != "unknown"
        ]
        ids = disclosed_ids or []
        return (
            metrics.confidence.compensation_confidence,
            metrics.compensation.valid_salary_sample_count,
            relevant_count,
            ids,
            ids[:3],
        )

    # Demand / employer / recency insights are backed by the full relevant posting set.
    draft_examples = [
        pid for pid in dict.fromkeys(getattr(item, "supporting_posting_ids", []) or []) if pid in set(all_ids)
    ]
    examples = draft_examples[:3] if draft_examples else all_ids[:3]
    return (
        metrics.confidence.demand_confidence,
        relevant_count,
        relevant_count,
        all_ids,
        examples,
    )


def _build_deterministic_fallback_brief(
    *,
    metrics: ComputedMarketMetrics,
    plan: SearchPlan,
    postings: list[JobPosting],
    evidence_registry: list[EvidenceRecord],
    run_notes: BriefRunNotes,
) -> MarketBrief:
    """Assemble a 100% deterministic, zero-hallucination MarketBrief when LLM synthesis fails."""
    d = metrics.demand
    c = metrics.compensation
    s = metrics.skills
    all_ids = [r.posting_id for r in evidence_registry]

    provider_note = (
        f"Provider search reported {d.provider_reported_total} total matching listings; "
        if d.provider_reported_total is not None
        else ""
    )
    summary = (
        f"{provider_note}Talent Market Scout retrieved {d.retrieved_count} postings and identified "
        f"{d.relevant_count} relevant postings across {d.unique_employers_count} unique employers for "
        f"{plan.canonical_role} in {plan.location}. "
        f"Hiring outlook is {metrics.hiring_outlook.category}"
        f"{' (provisional)' if metrics.hiring_outlook.is_provisional else ''}: "
        f"{metrics.hiring_outlook.reason_summary}"
    )

    insights: list[BriefInsight] = [
        BriefInsight(
            category="demand",
            finding=(
                f"Retrieved {d.retrieved_count} postings ({d.unique_count} unique, {d.relevant_count} relevant) "
                f"across {d.unique_employers_count} unique employers; {d.posting_recency.last_7_days} postings "
                f"were published in the last 7 days."
            ),
            confidence=metrics.confidence.demand_confidence,
            evidence_count=d.relevant_count,
            denominator_count=d.relevant_count,
            example_posting_ids=all_ids[:3],
            supporting_posting_ids=all_ids,
            caveat="Retrieved sample reflects active provider listings and does not represent total market supply.",
        )
    ]

    disclosed_ids = [
        p.provider_job_id
        for p in postings
        if ((p.salary_min is not None and p.salary_min > 0) or (p.salary_max is not None and p.salary_max > 0))
        and not (p.salary_min is not None and p.salary_max is not None and p.salary_min > p.salary_max)
        and p.salary_prediction_status == "explicit"
        and (not p.salary_currency or p.salary_currency.upper() == c.target_currency.upper())
        and p.salary_period != "unknown"
    ]
    if c.valid_salary_sample_count > 0 and c.median_annual is not None:
        comp_finding = (
            f"Across {c.valid_salary_sample_count} valid employer-disclosed {c.target_currency} postings "
            f"({c.salary_disclosure_rate * 100:.1f}% overall salary disclosure rate), median annual compensation is "
            f"{c.target_currency} {c.median_annual:,.0f} (middle 50%: {c.p25_annual:,.0f} to {c.p75_annual:,.0f})."
        )
    else:
        comp_finding = (
            f"No valid employer-disclosed {c.target_currency} annual salaries were available across "
            f"{d.relevant_count} relevant postings ({c.disclosed_salary_count} disclosed in total, "
            f"{c.excluded_incompatible_currency_count} excluded for incompatible currency)."
        )
    insights.append(
        BriefInsight(
            category="compensation",
            finding=comp_finding,
            confidence=metrics.confidence.compensation_confidence,
            evidence_count=c.valid_salary_sample_count,
            denominator_count=d.relevant_count,
            example_posting_ids=disclosed_ids[:3],
            supporting_posting_ids=disclosed_ids,
            caveat="; ".join(c.limitations) if c.limitations else "Disclosed salaries only; predicted figures excluded.",
        )
    )

    if s.top_skills:
        top_skill = s.top_skills[0]
        insights.append(
            BriefInsight(
                category="skills",
                finding=(
                    f"Top extracted skill is {top_skill.skill_name}, explicitly mentioned in "
                    f"{top_skill.frequency} posting(s) out of {d.relevant_count} relevant postings ({top_skill.percentage:.1f}%)."
                ),
                confidence=top_skill.confidence,
                evidence_count=top_skill.frequency,
                denominator_count=d.relevant_count,
                example_posting_ids=top_skill.supporting_posting_ids[:3],
                supporting_posting_ids=top_skill.supporting_posting_ids,
                caveat="Extracted strictly from available posting descriptions; unstated skills are not assumed.",
            )
        )

    return MarketBrief(
        summary=summary,
        insights=insights,
        recommendations=BriefRecommendations(
            suggested_job_title=plan.canonical_role,
            salary_band=_format_salary_band(metrics),
            top_skills_to_lead=[sk.skill_name for sk in s.top_skills[:6]],
        ),
        hiring_outlook=BriefHiringOutlook(
            category=metrics.hiring_outlook.category,
            one_line_reason=metrics.hiring_outlook.reason_summary,
            uncertainty=metrics.hiring_outlook.uncertainty_note,
            is_provisional=metrics.hiring_outlook.is_provisional,
        ),
        run_notes=run_notes,
        evidence_registry=evidence_registry,
    )


def synthesize_market_brief(
    *,
    metrics: ComputedMarketMetrics,
    postings: list[JobPosting],
    plan: SearchPlan,
    state: dict[str, Any],
    settings: Settings,
    llm_factory: Callable[[], Any] | None = None,
) -> tuple[MarketBrief, list[str]]:
    """Generate and validate MarketBrief using bounded structured LLM retries with deterministic fallback."""
    evidence_registry = build_evidence_registry(
        postings,
        skill_stats=metrics.skills.top_skills,
        extractions=state.get("batch_analysis_results") or [],
    )
    valid_ids = {r.posting_id for r in evidence_registry}
    run_notes = _build_run_notes(state=state, metrics=metrics)
    warnings: list[str] = []

    if llm_factory is None or not postings:
        if not postings:
            warnings.append("Zero relevant postings retrieved; generated grounded deterministic brief.")
        return (
            _build_deterministic_fallback_brief(
                metrics=metrics,
                plan=plan,
                postings=postings,
                evidence_registry=evidence_registry,
                run_notes=run_notes,
            ),
            warnings,
        )

    metrics_payload = {
        "demand": metrics.demand.model_dump(mode="json"),
        "compensation": metrics.compensation.model_dump(mode="json"),
        "top_skills": [sk.model_dump(mode="json") for sk in metrics.skills.top_skills[:12]],
        "confidence": metrics.confidence.model_dump(mode="json"),
        "hiring_outlook": metrics.hiring_outlook.model_dump(mode="json"),
        "analysis_coverage": {
            "total_batches": metrics.analysis_coverage.total_batches,
            "succeeded_batches": metrics.analysis_coverage.succeeded_batches,
            "failed_batches": metrics.analysis_coverage.failed_batches,
            "analyzed_posting_count": metrics.analysis_coverage.analyzed_posting_count,
        },
        "valid_posting_ids": sorted(valid_ids)[:60],
    }

    max_attempts = max(1, settings.max_llm_retries + 1)
    last_error: str | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            llm = llm_factory()
            structured = llm.with_structured_output(MarketBriefNarrativeDraft)
            retry_note = (
                f"\nPrevious validation error to fix: {last_error}" if last_error else ""
            )
            prompt = (
                f"Target Role: {plan.canonical_role}\n"
                f"Location: {plan.location} ({plan.country})\n"
                f"Computed Metrics & Valid IDs:\n{json.dumps(metrics_payload, indent=2)}\n"
                f"{retry_note}"
            )
            draft = structured.invoke(
                [
                    {"role": "system", "content": MARKET_BRIEF_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ]
            )
            if not isinstance(draft, MarketBriefNarrativeDraft):
                draft = MarketBriefNarrativeDraft.model_validate(
                    draft.model_dump() if isinstance(draft, BaseModel) else draft
                )

            validate_narrative_draft(
                draft,
                metrics=metrics,
                plan=plan,
                valid_posting_ids=valid_ids,
            )

            all_ids = [r.posting_id for r in evidence_registry]
            bound_insights: list[BriefInsight] = []
            for item in draft.insights:
                conf, ev_count, denom, supp_ids, ex_ids = _resolve_insight_evidence(
                    category=item.category,
                    item=item,
                    metrics=metrics,
                    postings=postings,
                    all_ids=all_ids,
                    target_currency=plan.currency,
                )
                bound_insights.append(
                    BriefInsight(
                        category=item.category,
                        finding=item.finding,
                        confidence=conf,
                        evidence_count=ev_count,
                        denominator_count=denom,
                        example_posting_ids=ex_ids,
                        supporting_posting_ids=supp_ids,
                        caveat=item.caveat,
                    )
                )

            top_skill_names = [sk.skill_name for sk in metrics.skills.top_skills[:6]]
            validated_lead_skills = [
                s for s in draft.top_skills_to_lead if s in {sk.skill_name for sk in metrics.skills.top_skills}
            ] or top_skill_names

            brief = MarketBrief(
                summary=draft.summary,
                insights=bound_insights,
                recommendations=BriefRecommendations(
                    suggested_job_title=draft.suggested_job_title.strip() or plan.canonical_role,
                    salary_band=_format_salary_band(metrics),
                    top_skills_to_lead=validated_lead_skills,
                ),
                hiring_outlook=BriefHiringOutlook(
                    category=metrics.hiring_outlook.category,
                    one_line_reason=draft.outlook_one_line_reason,
                    uncertainty=draft.outlook_uncertainty,
                    is_provisional=metrics.hiring_outlook.is_provisional,
                ),
                run_notes=run_notes,
                evidence_registry=evidence_registry,
            )
            return brief, warnings
        except Exception as exc:
            last_error = redact_text(str(exc), settings.secret_values())
            logger.warning(
                "MarketBrief synthesis attempt %s/%s failed validation: %s",
                attempt,
                max_attempts,
                last_error,
            )

    warnings.append(
        f"LLM brief narrative failed validation after {max_attempts} attempts ({last_error}); "
        "used strictly grounded deterministic brief."
    )
    return (
        _build_deterministic_fallback_brief(
            metrics=metrics,
            plan=plan,
            postings=postings,
            evidence_registry=evidence_registry,
            run_notes=run_notes,
        ),
        warnings,
    )


def render_brief_markdown(brief: MarketBrief) -> str:
    """Render readable Markdown strictly from a validated MarketBrief Pydantic object."""
    lines: list[str] = [
        f"# Talent Market Scout Brief: {brief.recommendations.suggested_job_title}",
        "",
        "## 1. Executive Summary",
        "",
        brief.summary,
        "",
        "## 2. Key Insights",
        "",
    ]

    for idx, insight in enumerate(brief.insights, start=1):
        ex_ids = insight.example_posting_ids or insight.supporting_posting_ids[:3]
        ids_preview = ", ".join(ex_ids)
        denom_text = (
            f" out of {insight.denominator_count} relevant postings"
            if insight.denominator_count > 0
            else ""
        )
        lines.extend(
            [
                f"### Insight {idx} [{insight.confidence} Confidence]",
                f"- **Finding:** {insight.finding}",
                f"- **Supporting Evidence:** {insight.evidence_count} supporting posting(s){denom_text}",
                f"- **Example Posting IDs:** `{ids_preview or 'None'}`",
                f"- **Caveat:** {insight.caveat}",
                "",
            ]
        )

    skills_str = ", ".join(brief.recommendations.top_skills_to_lead) or "Unavailable (no skills extracted)"
    lines.extend(
        [
            "## 3. Recommendations",
            "",
            f"- **Suggested Job Title:** {brief.recommendations.suggested_job_title}",
            f"- **Salary Band:** {brief.recommendations.salary_band}",
            f"- **Top Skills to Lead With:** {skills_str}",
            "",
            "## 4. Hiring Outlook",
            "",
            f"- **Category:** {brief.hiring_outlook.category}"
            + (" *(Provisional)*" if brief.hiring_outlook.is_provisional else ""),
            f"- **Reason:** {brief.hiring_outlook.one_line_reason}",
            f"- **Uncertainty:** {brief.hiring_outlook.uncertainty}",
            "",
            "## 5. Run Notes",
            "",
            f"- **Original Request:** {brief.run_notes.original_request}",
            f"- **Search Retries:** {brief.run_notes.search_retries}",
            f"- **Search Termination Reason:** {brief.run_notes.search_termination_reason or 'completed'}",
            f"- **Postings Analysed:** {brief.run_notes.postings_analysed}",
            f"- **Disclosed Salary Sample Count:** {brief.run_notes.salary_sample_count}",
        ]
    )

    if brief.run_notes.questions_asked:
        lines.append("- **Clarification Questions:** " + " | ".join(brief.run_notes.questions_asked))
    if brief.run_notes.assumptions:
        lines.append("- **Assumptions:**")
        for item in brief.run_notes.assumptions:
            lines.append(f"  - {item}")
    if brief.run_notes.api_errors:
        lines.append("- **API Errors:**")
        for err in brief.run_notes.api_errors:
            lines.append(f"  - {err}")
    if brief.run_notes.data_limitations:
        lines.append("- **Data Limitations:**")
        for lim in brief.run_notes.data_limitations:
            lines.append(f"  - {lim}")

    lines.extend(
        [
            "",
            "## 6. Evidence Registry",
            "",
            "| Posting ID | Title | Employer | Date | Source URL |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for rec in brief.evidence_registry:
        employer = rec.employer or "Unknown"
        date_val = rec.posting_date or "Unknown"
        url_val = rec.source_url or "Unavailable"
        lines.append(f"| `{rec.posting_id}` | {rec.title} | {employer} | {date_val} | {url_val} |")

    lines.append("")
    return "\n".join(lines)
