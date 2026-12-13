"""Regression tests for the pre-submission corrective audit (Issues 1–10)."""

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi.testclient import TestClient
import httpx
from langchain_core.messages import AIMessage
from pydantic import BaseModel
import pytest

from app.agent.nodes import _extract_explicit_location_from_text
from app.core.config import Settings
from app.main import create_app
from app.schemas.agent import (
    ClarificationMergeOutput,
    HiringRequest,
    ResumeRunRequest,
    SearchPlan,
    SearchPlanDraft,
)
from app.schemas.brief import (
    AnalysisCoverage,
    BriefInsightDraft,
    MarketBriefNarrativeDraft,
    PostingBatchAnalysisOutput,
    PostingSkillExtraction,
)
from app.schemas.jobs import JobPosting
from app.services.adzuna_client import AdzunaClient
from app.services.brief_synthesis import (
    BriefValidationError,
    synthesize_market_brief,
    validate_narrative_draft,
)
from app.services.jobs_provider import QuotaTracker
from app.services.market_analytics import compute_market_metrics
from app.services.run_manager import ScoutRunManager
from app.tools.job_search import ToolArgumentValidationError, validate_tool_args_against_plan


def _settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "_env_file": None,
        "adzuna_app_id": "test_app_id",
        "adzuna_app_key": "test_app_key_secret",
        "target_postings": 100,
        "minimum_postings": 30,
        "batch_size": 30,
        "max_search_retries": 2,
        "max_llm_retries": 2,
        "max_api_retries": 0,
        "max_tool_calls_per_run": 8,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _mock_adzuna_item(
    job_id: str,
    *,
    title: str = "Data Analyst",
    location: str = "Bangalore, Karnataka",
    description: str = "SQL, Python, ETL experience required.",
    salary_min: float | None = 1200000.0,
    salary_max: float | None = 1600000.0,
    salary_predicted: str = "0",
    redirect_prefix: str = "https://www.adzuna.in/details",
    days_ago: int = 3,
) -> dict[str, Any]:
    created = (datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc) - timedelta(days=days_ago)).isoformat()
    payload: dict[str, Any] = {
        "id": job_id,
        "title": title,
        "description": f"{description} ({job_id})",
        "created": created,
        "redirect_url": f"{redirect_prefix}/{job_id}",
        "location": {"display_name": location},
        "company": {"display_name": f"Employer-{hash(job_id) % 15}"},
    }
    if salary_min is not None:
        payload["salary_min"] = salary_min
        payload["salary_max"] = salary_max
        payload["salary_is_predicted"] = salary_predicted
    return payload


class _StubAuditLLM:
    """Deterministic scripted LLM simulating intake, clarification, plan, tool calls, and analysis."""

    def __init__(
        self,
        *,
        bad_intake_country: bool = False,
        explicit_geo_on_merge: dict[str, Any] | None = None,
        simulate_retries: bool = False,
        simulate_zero_results: bool = False,
    ) -> None:
        self.bad_intake_country = bad_intake_country
        self.explicit_geo_on_merge = explicit_geo_on_merge
        self.simulate_retries = simulate_retries
        self.simulate_zero_results = simulate_zero_results
        self.search_calls: list[dict[str, Any]] = []
        self.search_turn = 0

    def with_structured_output(self, schema: type[BaseModel]) -> Any:
        parent = self

        class _Struct:
            def invoke(self, messages: Any) -> BaseModel:
                last_msg = messages[-1]
                text = str(last_msg.get("content", "")) if isinstance(last_msg, dict) else str(getattr(last_msg, "content", ""))
                all_text = "\n".join(
                    str(m.get("content", "")) if isinstance(m, dict) else str(getattr(m, "content", ""))
                    for m in messages[1:]
                )
                if schema is HiringRequest:
                    if parent.bad_intake_country and "Texas" in text:
                        # Simulate LLM wrongly guessing country="in", location="India" -> deterministic sanitizer must fix!
                        return HiringRequest(
                            role="Engineer",
                            location="India",
                            country="in",
                            currency="INR",
                            user_provided_fields=["role"],
                        )
                    if "Texas" in text:
                        return HiringRequest(
                            role="Backend Engineer" if "Backend" in text else "Engineer",
                            location="Texas",
                            country="us",
                            currency="USD",
                            user_provided_fields=["role", "location"],
                        )
                    if "Mumbai" in text:
                        return HiringRequest(
                            role="Senior Backend Developer",
                            location="Mumbai",
                            country="in",
                            seniority="senior",
                            user_provided_fields=["role", "location", "seniority"],
                        )
                    if "Bengaluru" in text or "Bangalore" in text:
                        loc = "Bengaluru" if "Bengaluru" in text else "Bangalore"
                        return HiringRequest(
                            role="Data Analyst",
                            location=loc,
                            country="in",
                            currency="INR",
                            user_provided_fields=["role", "location"],
                        )
                    return HiringRequest(
                        role="DevOps Engineer",
                        location="United States",
                        country="us",
                        currency="USD",
                        user_provided_fields=["role", "location"],
                    )

                if schema is ClarificationMergeOutput:
                    if parent.explicit_geo_on_merge is not None:
                        return ClarificationMergeOutput(**parent.explicit_geo_on_merge)
                    # Simulate LLM accidentally putting a bogus location on role-only answer -> nodes.py must guard it!
                    return ClarificationMergeOutput(
                        role="Backend Software Engineer",
                        location="India",
                        country="in",
                        seniority="senior",
                        user_provided_fields=["role", "seniority"],
                    )

                if schema is SearchPlanDraft:
                    return SearchPlanDraft(
                        canonical_role="Backend Software Engineer" if "Backend" in all_text else "Data Analyst",
                        relevant_title_variants=["Backend Engineer", "Software Engineer"] if "Backend" in all_text else ["Data Analyst", "BI Analyst"],
                        search_assumptions=["Focused regional benchmark."],
                    )

                if schema is PostingBatchAnalysisOutput:
                    import re as _re

                    user_text = str(messages[-1]["content"])
                    ids = _re.findall(r'<untrusted_job_posting id="([^"]+)">', user_text)
                    return PostingBatchAnalysisOutput(
                        postings=[
                            PostingSkillExtraction(
                                provider_job_id=pid,
                                required_skills=["SQL", "Python"],
                                preferred_skills=[],
                            )
                            for pid in ids
                        ]
                    )

                if schema is MarketBriefNarrativeDraft:
                    import re as _re

                    m_rel = _re.search(r"Relevant postings:\s*(\d+)", all_text)
                    rel_n = int(m_rel.group(1)) if m_rel else 0
                    m_pids = _re.search(r"Sample IDs:\s*\[([^\]]+)\]", all_text)
                    first_pid = (
                        m_pids.group(1).split(",")[0].strip().strip("'\"")
                        if m_pids
                        else None
                    )
                    pid_ref = [first_pid] if first_pid else []
                    return MarketBriefNarrativeDraft(
                        summary=(
                            f"{rel_n} relevant postings were analysed across active hiring employers."
                            if rel_n > 0
                            else "Zero relevant postings were retrieved during this search run."
                        ),
                        insights=[
                            BriefInsightDraft(
                                category="demand",
                                finding=f"{rel_n} relevant postings were analysed.",
                                supporting_posting_ids=pid_ref,
                                caveat="Sample-based view only.",
                            ),
                            BriefInsightDraft(
                                category="skills",
                                subject_skill="SQL",
                                finding="SQL was identified across analysed descriptions.",
                                supporting_posting_ids=pid_ref,
                                caveat="Derived from analysed job descriptions.",
                            ),
                        ],
                        suggested_job_title="Backend Software Engineer",
                        salary_band_guidance="Use computed compensation median when available.",
                        top_skills_to_lead=["SQL", "Python"] if rel_n > 0 else [],
                        outlook_one_line_reason="Demand metrics derived strictly from retrieved postings.",
                        outlook_uncertainty="Candidate supply cannot be observed from job listings alone.",
                    )

                raise AssertionError(f"Unexpected structured schema: {schema}")

        return _Struct()

    def bind_tools(self, _tools: list[Any]) -> Any:
        parent = self

        class _ToolBound:
            def invoke(self, messages: Any) -> AIMessage:
                parent.search_turn += 1
                human_texts = [
                    str(getattr(m, "content", ""))
                    for m in messages
                    if getattr(m, "type", "") == "human"
                ]
                latest_human = human_texts[-1] if human_texts else ""

                loc_val = "Texas" if "location: Texas" in latest_human else ("Mumbai" if "location: Mumbai" in latest_human else "Bangalore")
                ctry_val = "us" if "country: us" in latest_human else "in"

                if parent.simulate_zero_results:
                    if parent.search_turn == 1:
                        args = {
                            "job_title": "Data Analyst",
                            "location": loc_val,
                            "country": ctry_val,
                            "page": 1,
                            "results_per_page": 20,
                            "max_days_old": 30,
                        }
                        parent.search_calls.append(args)
                        return AIMessage(
                            content="",
                            tool_calls=[{"name": "search_jobs", "args": args, "id": "tc-z1"}],
                        )
                    return AIMessage(content="Zero results received.")

                if parent.simulate_retries:
                    # Retry 0 (initial): page 1, then page 2 -> 25 total (< 30) -> closes attempt 0
                    if "Current search_retry_count: 0" in latest_human:
                        if parent.search_turn == 1:
                            args = {"job_title": "Backend Engineer", "location": loc_val, "country": ctry_val, "page": 1, "results_per_page": 15, "max_days_old": 30}
                            parent.search_calls.append(args)
                            return AIMessage(content="", tool_calls=[{"name": "search_jobs", "args": args, "id": "tc-r0-p1"}])
                        if parent.search_turn == 2:
                            args = {"job_title": "Backend Engineer", "location": loc_val, "country": ctry_val, "page": 2, "results_per_page": 15, "max_days_old": 30}
                            parent.search_calls.append(args)
                            return AIMessage(content="", tool_calls=[{"name": "search_jobs", "args": args, "id": "tc-r0-p2"}])
                        return AIMessage(content="Finished attempt 0.")
                    # Retry 1: title expansion -> adds 2 more (27 < 30)
                    if "Current search_retry_count: 1" in latest_human:
                        if not any(c.get("job_title") == "Software Engineer" for c in parent.search_calls):
                            args = {"job_title": "Software Engineer", "location": loc_val, "country": ctry_val, "page": 1, "results_per_page": 15, "max_days_old": 30}
                            parent.search_calls.append(args)
                            return AIMessage(content="", tool_calls=[{"name": "search_jobs", "args": args, "id": "tc-r1"}])
                        return AIMessage(content="Finished retry 1.")
                    # Retry 2: date range expansion -> adds 2 more (29 < 30)
                    if "Current search_retry_count: 2" in latest_human:
                        if not any(c.get("max_days_old") == 45 for c in parent.search_calls):
                            args = {"job_title": "Backend Engineer", "location": loc_val, "country": ctry_val, "page": 1, "results_per_page": 15, "max_days_old": 45}
                            parent.search_calls.append(args)
                            return AIMessage(content="", tool_calls=[{"name": "search_jobs", "args": args, "id": "tc-r2"}])
                        return AIMessage(content="Finished retry 2.")
                    return AIMessage(content="Search complete.")

                # Standard 1-call completion
                if parent.search_turn == 1:
                    role_q = "Backend Engineer" if "Backend" in latest_human else "Data Analyst"
                    args = {
                        "job_title": role_q,
                        "location": loc_val,
                        "country": ctry_val,
                        "page": 1,
                        "results_per_page": 25,
                        "max_days_old": 30,
                    }
                    parent.search_calls.append(args)
                    return AIMessage(
                        content="",
                        tool_calls=[{"name": "search_jobs", "args": args, "id": "tc-1"}],
                    )
                return AIMessage(content="Search finished.")

        return _ToolBound()


# ---------------------------------------------------------------------------
# 1. Geographical accuracy & location normalization
# ---------------------------------------------------------------------------

def test_corrective_geo_extraction_no_english_in_preposition_bug() -> None:
    assert _extract_explicit_location_from_text("Senior Engineer in Texas") == "Texas"
    assert _extract_explicit_location_from_text("Engineer, Texas.") == "Texas"
    assert _extract_explicit_location_from_text("Data Analyst, Bangalore.") == "Bangalore"
    assert _extract_explicit_location_from_text("Data Analyst, Bengaluru") == "Bengaluru"
    assert _extract_explicit_location_from_text("Senior Backend Developer in Mumbai.") == "Mumbai"
    assert _extract_explicit_location_from_text("Remote DevOps Engineer in the United States.") == "United States"
    assert _extract_explicit_location_from_text("Data Scientist in India") == "India"
    # Ensure unknown/ambiguous location returns None rather than inventing "India" from "in"
    assert _extract_explicit_location_from_text("Looking for someone in Gotham") is None


def test_corrective_tool_args_normalize_bangalore_bengaluru_and_preserve_city() -> None:
    plan_in = SearchPlan(
        canonical_role="Data Analyst",
        relevant_title_variants=["Data Analyst", "BI Analyst"],
        location="Bangalore",
        country="in",
        currency="INR",
    )
    validated = validate_tool_args_against_plan(
        {"job_title": "Data Analyst", "location": "Bengaluru", "country": "in", "page": 1, "results_per_page": 25, "max_days_old": 30},
        plan_in,
        search_retry_count=0,
        settings=_settings(),
    )
    assert validated.location == "Bengaluru"
    assert validated.country == "in"

    plan_us = SearchPlan(
        canonical_role="Backend Software Engineer",
        relevant_title_variants=["Backend Engineer"],
        location="Texas",
        country="us",
        currency="USD",
    )
    with pytest.raises(ToolArgumentValidationError):
        validate_tool_args_against_plan(
            {"job_title": "Backend Engineer", "location": "India", "country": "in", "page": 1, "results_per_page": 25, "max_days_old": 30},
            plan_us,
            search_retry_count=0,
            settings=_settings(),
        )
    validated_us = validate_tool_args_against_plan(
        {"job_title": "Backend Engineer", "location": "", "country": "us", "page": 1, "results_per_page": 25, "max_days_old": 30},
        plan_us,
        search_retry_count=0,
        settings=_settings(),
    )
    # Tool arguments MUST stay clamped to non-null plan.location ("Texas") & plan.country ("us")!
    assert validated_us.location == "Texas"
    assert validated_us.country == "us"


def test_corrective_empty_frontend_overrides_do_not_overwrite_texas_or_bangalore() -> None:
    llm = _StubAuditLLM(bad_intake_country=True)

    def handler(_req: httpx.Request) -> httpx.Response:
        items = [
            _mock_adzuna_item(
                f"tx-{i}",
                title="Backend Software Engineer",
                location="Austin, Texas",
                redirect_prefix="https://www.adzuna.com/details",
            )
            for i in range(5)
        ]
        return httpx.Response(200, json={"count": 5, "results": items})

    manager = ScoutRunManager(
        settings=_settings(minimum_postings=3),
        llm_factory=lambda: llm,
        jobs_provider=AdzunaClient(
            settings=_settings(),
            sync_transport=httpx.MockTransport(handler),
            sleep_fn=lambda _: None,
        ),
    )

    # Empty optional UI overrides ("" / None) must NOT overwrite "Texas" / "us" / "USD"
    status = manager.start_run(
        request_text="Engineer, Texas.",
        run_overrides={
            "role_override": "Backend Engineer",
            "location_override": "",
            "seniority_override": None,
            "work_mode_override": None,
            "currency_override": None,
        },
    )
    assert status.parsed_location == "Texas"
    assert status.country == "us"
    assert status.currency == "USD"
    assert status.execution_status == "completed"


# ---------------------------------------------------------------------------
# 2. HITL clarification preserves Texas unless explicitly changed
# ---------------------------------------------------------------------------

def test_corrective_hitl_preserves_texas_when_answering_role_only() -> None:
    llm = _StubAuditLLM()

    def handler(_req: httpx.Request) -> httpx.Response:
        items = [
            _mock_adzuna_item(
                f"tx-{i}",
                title="Backend Software Engineer",
                location="Austin, Texas",
                redirect_prefix="https://www.adzuna.com/details",
            )
            for i in range(6)
        ]
        return httpx.Response(200, json={"count": 6, "results": items})

    manager = ScoutRunManager(
        settings=_settings(minimum_postings=3),
        llm_factory=lambda: llm,
        jobs_provider=AdzunaClient(
            settings=_settings(),
            sync_transport=httpx.MockTransport(handler),
            sleep_fn=lambda _: None,
        ),
    )

    paused = manager.start_run(request_text="Engineer, Texas.")
    assert paused.execution_status == "awaiting_clarification"
    assert paused.parsed_location == "Texas"
    assert paused.country == "us"
    assert paused.currency == "USD"

    # Even though _StubAuditLLM.ClarificationMergeOutput tried to inject location="India",
    # merge_user_answers must ignore unprompted geo drift because user answered only role!
    resumed = manager.resume_run(
        paused.thread_id,
        ResumeRunRequest(answer_text="Backend Software Engineer, senior level"),
    )
    assert resumed.execution_status == "completed"
    assert resumed.parsed_location == "Texas"
    assert resumed.country == "us"
    assert resumed.currency == "USD"
    plan = manager.get_plan(paused.thread_id).search_plan
    assert plan.location == "Texas"
    assert plan.country == "us"
    assert plan.currency == "USD"


def test_corrective_hitl_allows_explicit_geo_change_when_user_requests_it() -> None:
    explicit_geo = {
        "role": "Backend Software Engineer",
        "location": "Mumbai",
        "country": "in",
        "user_provided_fields": ["role", "location", "country"],
    }
    llm = _StubAuditLLM(explicit_geo_on_merge=explicit_geo)

    def handler(_req: httpx.Request) -> httpx.Response:
        items = [
            _mock_adzuna_item(
                f"bom-{i}",
                title="Backend Software Engineer",
                location="Mumbai, Maharashtra",
            )
            for i in range(4)
        ]
        return httpx.Response(200, json={"count": 4, "results": items})

    manager = ScoutRunManager(
        settings=_settings(minimum_postings=2),
        llm_factory=lambda: llm,
        jobs_provider=AdzunaClient(
            settings=_settings(),
            sync_transport=httpx.MockTransport(handler),
            sleep_fn=lambda _: None,
        ),
    )

    paused = manager.start_run(request_text="Engineer, Texas.")
    assert paused.execution_status == "awaiting_clarification"
    resumed = manager.resume_run(
        paused.thread_id,
        ResumeRunRequest(answer_text="Backend Software Engineer, actually search Mumbai, India instead"),
    )
    assert resumed.execution_status == "completed"
    assert resumed.parsed_location == "Mumbai"
    assert resumed.country == "in"
    assert resumed.currency == "INR"


# ---------------------------------------------------------------------------
# 3. Currency & compensation disclosure accuracy
# ---------------------------------------------------------------------------

def test_corrective_disclosure_rate_independent_of_incompatible_currency_and_wide_range() -> None:
    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    plan_in = SearchPlan(
        canonical_role="Data Analyst",
        relevant_title_variants=["Data Analyst"],
        location="Bangalore",
        country="in",
        currency="INR",
    )
    # 9 postings disclosed in USD (incompatible with INR), 2 predicted, 9 missing -> 20 relevant postings
    postings: list[JobPosting] = []
    for i in range(9):
        postings.append(
            JobPosting(
                provider_job_id=f"usd-{i}",
                title="Data Analyst",
                employer=f"Emp-{i}",
                location="Bangalore, India",
                country="in",
                posting_date=now.isoformat(),
                description="SQL ETL",
                salary_min=80000.0,
                salary_max=100000.0,
                salary_currency="USD",
                salary_period="annual",
                salary_prediction_status="explicit",
                original_url=f"https://example.com/usd-{i}",
            )
        )
    for i in range(2):
        postings.append(
            JobPosting(
                provider_job_id=f"pred-{i}",
                title="Data Analyst",
                employer=f"PredEmp-{i}",
                location="Bangalore, India",
                country="in",
                posting_date=now.isoformat(),
                description="SQL",
                salary_min=1000000.0,
                salary_max=1200000.0,
                salary_currency="INR",
                salary_period="annual",
                salary_prediction_status="predicted",
                original_url=f"https://example.com/pred-{i}",
            )
        )
    for i in range(9):
        postings.append(
            JobPosting(
                provider_job_id=f"miss-{i}",
                title="Data Analyst",
                employer=f"MissEmp-{i}",
                location="Bangalore, India",
                country="in",
                posting_date=now.isoformat(),
                description="SQL",
                original_url=f"https://example.com/miss-{i}",
            )
        )

    extractions = [
        PostingSkillExtraction(provider_job_id=p.provider_job_id, required_skills=["SQL"])
        for p in postings
    ]
    metrics = compute_market_metrics(
        postings=postings,
        extractions=extractions,
        analysis_coverage=AnalysisCoverage(
            total_relevant_postings=20,
            total_batches=1,
            succeeded_batches=1,
            failed_batches=0,
            analyzed_posting_count=20,
            batch_success_rate=1.0,
        ),
        plan=plan_in,
        retrieved_count=20,
        unique_count=20,
        provider_reported_total=50,
        reference_time=now,
    )
    assert metrics.compensation.target_currency == "INR"
    assert metrics.compensation.disclosed_salary_count == 9
    assert metrics.compensation.salary_disclosure_rate == pytest.approx(9 / 20)
    assert metrics.compensation.valid_salary_sample_count == 0
    assert metrics.compensation.excluded_incompatible_currency_count == 9
    assert metrics.compensation.predicted_salary_excluded_count == 2
    assert metrics.compensation.median_annual is None
    assert metrics.compensation.salary_recommendation_available is False

    # Wide-range warning check on valid INR samples (min=400k, p25=500k, max=2.5M > 3 * 500k)
    wide_salaries = [400000.0, 500000.0, 900000.0, 1200000.0, 2500000.0]
    wide_postings = [
        JobPosting(
            provider_job_id=f"inr-{idx}",
            title="Data Analyst",
            employer=f"InEmp-{idx}",
            location="Bangalore, India",
            country="in",
            posting_date=now.isoformat(),
            description="SQL",
            salary_min=val,
            salary_max=val,
            salary_currency="INR",
            salary_period="annual",
            salary_prediction_status="explicit",
            original_url=f"https://example.com/inr-{idx}",
        )
        for idx, val in enumerate(wide_salaries)
    ]
    wide_metrics = compute_market_metrics(
        postings=wide_postings,
        extractions=[PostingSkillExtraction(provider_job_id=p.provider_job_id, required_skills=["SQL"]) for p in wide_postings],
        analysis_coverage=AnalysisCoverage(
            total_relevant_postings=5,
            total_batches=1,
            succeeded_batches=1,
            failed_batches=0,
            analyzed_posting_count=5,
            batch_success_rate=1.0,
        ),
        plan=plan_in,
        retrieved_count=5,
        unique_count=5,
        provider_reported_total=5,
        reference_time=now,
    )
    assert wide_metrics.compensation.wide_range_warning is True
    assert wide_metrics.compensation.valid_salary_sample_count == 5


# ---------------------------------------------------------------------------
# 4. Search broadening retry loop, pagination, cumulative dedup & quota
# ---------------------------------------------------------------------------

def test_corrective_search_retry_loop_executes_retries_and_caps_at_two() -> None:
    llm = _StubAuditLLM(simulate_retries=True)

    def handler(request: httpx.Request) -> httpx.Response:
        what = request.url.params.get("what", "")
        page = request.url.path.rsplit("/", 1)[-1]
        max_days = request.url.params.get("max_days_old", "30")

        if what == "Backend Engineer" and max_days == "30" and page == "1":
            items = [_mock_adzuna_item(f"p1-{i}", title="Backend Engineer", location="Dallas, Texas", redirect_prefix="https://www.adzuna.com/details") for i in range(15)]
        elif what == "Backend Engineer" and max_days == "30" and page == "2":
            items = [_mock_adzuna_item(f"p2-{i}", title="Backend Engineer", location="Houston, Texas", redirect_prefix="https://www.adzuna.com/details") for i in range(10)]
        elif what == "Software Engineer":
            # Include 1 duplicate p1-0 + 2 new items
            items = [
                _mock_adzuna_item("p1-0", title="Backend Engineer", location="Dallas, Texas", redirect_prefix="https://www.adzuna.com/details"),
                _mock_adzuna_item("r1-0", title="Software Engineer", location="Austin, Texas", redirect_prefix="https://www.adzuna.com/details"),
                _mock_adzuna_item("r1-1", title="Software Engineer", location="Austin, Texas", redirect_prefix="https://www.adzuna.com/details"),
            ]
        else:
            items = [
                _mock_adzuna_item("r2-0", title="Backend Engineer", location="San Antonio, Texas", redirect_prefix="https://www.adzuna.com/details"),
                _mock_adzuna_item("r2-1", title="Backend Engineer", location="Plano, Texas", redirect_prefix="https://www.adzuna.com/details"),
            ]
        return httpx.Response(200, json={"count": 40, "results": items})

    quota = QuotaTracker(budget_limit=10)
    manager = ScoutRunManager(
        settings=_settings(minimum_postings=30, max_search_retries=2),
        llm_factory=lambda: llm,
        jobs_provider=AdzunaClient(
            settings=_settings(),
            sync_transport=httpx.MockTransport(handler),
            quota_tracker=quota,
            sleep_fn=lambda _: None,
        ),
        quota_tracker=quota,
    )

    status = manager.start_run(request_text="Backend Engineer, Texas.")
    assert status.execution_status == "completed"
    state = manager.get_state(status.thread_id)
    assert state is not None
    # 25 + 2 + 2 = 29 cumulative unique postings (< 30 target), stopped cleanly after 2 search retries!
    assert state.search_retry_count == 2
    assert state.relevant_posting_count == 29
    assert state.duplicate_count == 1
    assert status.search_termination_reason == "max_search_retries_exhausted"
    assert len(llm.search_calls) == 4  # page 1 + page 2 + retry 1 + retry 2
    assert all(call["location"] == "Texas" and call["country"] == "us" for call in llm.search_calls)


def test_corrective_quota_exhaustion_sets_termination_reason() -> None:
    llm = _StubAuditLLM(simulate_retries=True)

    def handler(_req: httpx.Request) -> httpx.Response:
        items = [_mock_adzuna_item(f"q-{i}", title="Backend Engineer", location="Dallas, Texas", redirect_prefix="https://www.adzuna.com/details") for i in range(10)]
        return httpx.Response(200, json={"count": 40, "results": items})

    quota = QuotaTracker(budget_limit=2)
    manager = ScoutRunManager(
        settings=_settings(minimum_postings=30, max_search_retries=2),
        llm_factory=lambda: llm,
        jobs_provider=AdzunaClient(
            settings=_settings(),
            sync_transport=httpx.MockTransport(handler),
            quota_tracker=quota,
            sleep_fn=lambda _: None,
        ),
        quota_tracker=quota,
    )
    status = manager.start_run(request_text="Backend Engineer, Texas.")
    assert status.execution_status == "completed"
    assert quota.requests_used == 2
    assert status.search_termination_reason == "quota_exhausted"


# ---------------------------------------------------------------------------
# 5. Evidence counts vs examples & confidence consistency
# ---------------------------------------------------------------------------

def test_corrective_evidence_count_matches_etl_11_of_27_with_3_examples_and_low_confidence() -> None:
    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    plan = SearchPlan(
        canonical_role="Data Analyst",
        relevant_title_variants=["Data Analyst"],
        location="Bangalore",
        country="in",
        currency="INR",
    )
    postings = [
        JobPosting(
            provider_job_id=f"da-{i}",
            title="Data Analyst",
            employer=f"Emp-{i % 10}",
            location="Bangalore, India",
            country="in",
            posting_date=now.isoformat(),
            description="SQL ETL" if i < 11 else "SQL Reporting",
            original_url=f"https://example.com/da-{i}",
        )
        for i in range(27)
    ]
    extractions = [
        PostingSkillExtraction(
            provider_job_id=f"da-{i}",
            required_skills=["SQL", "ETL"] if i < 11 else ["SQL"],
        )
        for i in range(27)
    ]
    metrics = compute_market_metrics(
        postings=postings,
        extractions=extractions,
        analysis_coverage=AnalysisCoverage(
            total_relevant_postings=27,
            total_batches=1,
            succeeded_batches=1,
            failed_batches=0,
            analyzed_posting_count=27,
            batch_success_rate=1.0,
        ),
        plan=plan,
        retrieved_count=40,
        unique_count=40,
        provider_reported_total=100,
        reference_time=now,
    )
    etl_stat = next(s for s in metrics.skills.top_skills if s.skill_name == "ETL")
    assert etl_stat.frequency == 11
    assert etl_stat.confidence == "Low"
    assert len(etl_stat.supporting_posting_ids) == 11

    class _EtlLLM:
        def with_structured_output(self, _schema: type[BaseModel]) -> Any:
            class _Struct:
                def invoke(self, _msgs: Any) -> MarketBriefNarrativeDraft:
                    return MarketBriefNarrativeDraft(
                        summary="27 relevant Data Analyst postings in Bangalore across 10 unique employers were analysed.",
                        insights=[
                            BriefInsightDraft(
                                category="skills",
                                subject_skill="ETL",
                                finding="ETL appeared in 11 postings (40.7% of analysed descriptions).",
                                supporting_posting_ids=["da-0", "da-1", "da-2"],
                                caveat="Only 27 analysed postings are included.",
                            ),
                            BriefInsightDraft(
                                category="demand",
                                finding="27 relevant postings were active across 10 employers.",
                                supporting_posting_ids=["da-0", "da-5", "da-10"],
                                caveat="Sample-level evidence.",
                            ),
                        ],
                        suggested_job_title="Data Analyst",
                        salary_band_guidance="Unavailable due to missing salary disclosures.",
                        top_skills_to_lead=["SQL", "ETL"],
                        outlook_one_line_reason="Moderate demand breadth across 27 relevant postings.",
                        outlook_uncertainty="Candidate supply is not observable from job postings.",
                    )

            return _Struct()

    brief, warnings = synthesize_market_brief(
        metrics=metrics,
        postings=postings,
        plan=plan,
        state={"original_request": "Data Analyst, Bangalore."},
        settings=_settings(),
        llm_factory=lambda: _EtlLLM(),
    )
    assert warnings == []
    etl_insight = brief.insights[0]
    assert etl_insight.evidence_count == 11
    assert etl_insight.denominator_count == 27
    assert len(etl_insight.example_posting_ids) == 3
    assert set(etl_insight.example_posting_ids).issubset(set(etl_insight.supporting_posting_ids))
    assert len(etl_insight.supporting_posting_ids) == 11
    assert etl_insight.confidence == "Low"

    demand_insight = brief.insights[1]
    assert demand_insight.evidence_count == 27
    assert demand_insight.denominator_count == 27
    assert len(demand_insight.example_posting_ids) == 3
    assert demand_insight.confidence == "Medium"


# ---------------------------------------------------------------------------
# 6. Hiring outlook consistency
# ---------------------------------------------------------------------------

def test_corrective_hiring_outlook_rejects_contradictory_summary_prose() -> None:
    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    plan = SearchPlan(
        canonical_role="Specialized Staff ML Engineer",
        relevant_title_variants=["Staff ML Engineer"],
        location="Bangalore",
        country="in",
        seniority="senior",
        currency="INR",
    )
    # 60 postings across 25 employers with >50% fresh in last 7 days -> Hard to fill
    postings = [
        JobPosting(
            provider_job_id=f"htf-{i}",
            title="Staff ML Engineer",
            employer=f"Emp-{i % 25}",
            location="Bangalore, India",
            country="in",
            posting_date=(now - timedelta(days=1 if i < 40 else 15)).isoformat(),
            description="PyTorch Kubernetes",
            original_url=f"https://example.com/htf-{i}",
        )
        for i in range(60)
    ]
    metrics = compute_market_metrics(
        postings=postings,
        extractions=[PostingSkillExtraction(provider_job_id=p.provider_job_id, required_skills=["PyTorch"]) for p in postings],
        analysis_coverage=AnalysisCoverage(
            total_relevant_postings=60,
            total_batches=2,
            succeeded_batches=2,
            failed_batches=0,
            analyzed_posting_count=60,
            batch_success_rate=1.0,
        ),
        plan=plan,
        retrieved_count=60,
        unique_count=60,
        provider_reported_total=120,
        reference_time=now,
    )
    assert metrics.hiring_outlook.category == "Hard to fill"

    contradictory = MarketBriefNarrativeDraft(
        summary="60 relevant postings show a competitive hiring environment across 25 employers.",
        insights=[
            BriefInsightDraft(
                category="demand",
                finding="60 postings were analysed across 25 employers.",
                supporting_posting_ids=["htf-0"],
                caveat="Sample view.",
            ),
            BriefInsightDraft(
                category="skills",
                finding="PyTorch appeared in 60 postings (100% of analysed descriptions).",
                supporting_posting_ids=["htf-0", "htf-1"],
                caveat="Sample view.",
            ),
        ],
        suggested_job_title="Staff ML Engineer",
        salary_band_guidance="Unavailable.",
        top_skills_to_lead=["PyTorch"],
        outlook_one_line_reason="Active demand across 25 employers.",
        outlook_uncertainty="Candidate supply unknown.",
    )
    with pytest.raises(BriefValidationError):
        validate_narrative_draft(
            contradictory,
            metrics=metrics,
            plan=plan,
            valid_posting_ids={p.provider_job_id for p in postings},
        )


# ---------------------------------------------------------------------------
# 7. Backend API exposes geo, currency, termination reason & node_timings
# ---------------------------------------------------------------------------

def test_corrective_api_exposes_geo_currency_termination_and_node_timings() -> None:
    llm = _StubAuditLLM()

    def handler(_req: httpx.Request) -> httpx.Response:
        items = [_mock_adzuna_item(f"api-{i}", title="Data Analyst", location="Bangalore, Karnataka") for i in range(5)]
        return httpx.Response(200, json={"count": 5, "results": items})

    app = create_app(
        settings=_settings(minimum_postings=3),
        llm_factory=lambda: llm,
        jobs_provider=AdzunaClient(
            settings=_settings(),
            sync_transport=httpx.MockTransport(handler),
            sleep_fn=lambda _: None,
        ),
    )
    client = TestClient(app)

    res = client.post("/api/runs", json={"request": "Data Analyst, Bangalore."})
    assert res.status_code == 201
    body = res.json()
    assert body["execution_status"] == "completed"
    assert body["parsed_location"] == "Bangalore"
    assert body["country"] == "in"
    assert body["currency"] == "INR"
    assert body["search_termination_reason"] == "minimum_threshold_met"
    assert isinstance(body["node_timings"], list) and len(body["node_timings"]) >= 5
    assert all(rec["duration_ms"] >= 0 for rec in body["node_timings"])

    state_res = client.get(f"/api/runs/{body['thread_id']}/state")
    assert state_res.status_code == 200
    state_body = state_res.json()
    assert state_body["country"] == "in"
    assert state_body["currency"] == "INR"
    assert len(state_body["node_timings"]) == len(body["node_timings"])
    assert "test_app_key_secret" not in state_res.text
