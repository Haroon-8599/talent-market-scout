"""Phase 4 tests: >200-posting batching, partial batch failure, salary normalization, skills, confidence, outlook, brief validation, and API exports."""

from datetime import datetime, timedelta, timezone
import json
from typing import Any

from fastapi.testclient import TestClient
import httpx
from langchain_core.messages import AIMessage, ToolMessage
import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.main import create_app
from app.schemas.agent import HiringRequest, SearchPlan, SearchPlanDraft
from app.schemas.brief import (
    AnalysisCoverage,
    BriefInsightDraft,
    MarketBrief,
    MarketBriefNarrativeDraft,
    PostingBatchAnalysisOutput,
    PostingSkillExtraction,
)
from app.schemas.jobs import JobPosting
from app.services.adzuna_client import AdzunaClient
from app.services.brief_synthesis import (
    BriefValidationError,
    render_brief_markdown,
    synthesize_market_brief,
    validate_narrative_draft,
)
from app.services.jobs_provider import QuotaTracker
from app.services.market_analytics import (
    compute_market_metrics,
    create_analysis_batches,
    normalize_skill_name,
)
from app.services.run_manager import ScoutRunManager


def _make_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "_env_file": None,
        "adzuna_app_id": "test_id",
        "adzuna_app_key": "test_key_secret",
        "target_postings": 250,
        "minimum_postings": 20,
        "batch_size": 30,
        "max_batch_estimated_tokens": 16000,
        "max_search_retries": 0,
        "max_llm_retries": 2,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _sample_postings(count: int, *, with_salary: bool = True) -> list[JobPosting]:
    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    out: list[JobPosting] = []
    for i in range(count):
        out.append(
            JobPosting(
                provider_job_id=f"post-{i}",
                title="Data Analyst" if i % 2 == 0 else "Senior Data Analyst",
                employer=f"Employer-{i % 18}",
                location="Bangalore, India",
                country="in",
                posting_date=(now - timedelta(days=i % 25)).isoformat(),
                description=(
                    "Looking for SQL, Python, Postgres, JS, K8s, Amazon Web Services, and React.js experience."
                ),
                salary_min=1000000.0 + (i * 10000.0) if with_salary else None,
                salary_max=1400000.0 + (i * 10000.0) if with_salary else None,
                salary_currency="INR" if with_salary else None,
                salary_period="annual" if with_salary else "unknown",
                salary_prediction_status="explicit" if with_salary else "unknown",
                original_url=f"https://example.com/jobs/{i}",
            )
        )
    return out


def test_batching_above_200_postings_respects_count_and_token_limits() -> None:
    postings = _sample_postings(230)
    batches = create_analysis_batches(postings, batch_size=30, max_estimated_tokens=16000)
    assert len(batches) == 8  # 7 * 30 + 20 = 230
    assert sum(len(b) for b in batches) == 230

    # Token cap triggers smaller batches when descriptions are large
    long_postings = [
        p.model_copy(update={"description": "SQL Python " * 350})
        for p in postings[:20]
    ]
    token_bounded = create_analysis_batches(long_postings, batch_size=30, max_estimated_tokens=3000)
    assert len(token_bounded) > 1
    assert sum(len(b) for b in token_bounded) == 20


def test_salary_normalization_periods_predicted_exclusion_and_missing_values() -> None:
    plan = SearchPlan(
        canonical_role="Software Engineer",
        relevant_title_variants=["Software Engineer"],
        location="Austin",
        country="us",
        currency="USD",
    )
    postings = [
        # Hourly: $50 * 40 * 52 = 104,000
        JobPosting(
            provider_job_id="s-hour",
            title="Software Engineer",
            country="us",
            salary_min=50.0,
            salary_max=50.0,
            salary_currency="USD",
            salary_period="hourly",
            salary_prediction_status="explicit",
        ),
        # Weekly: $2,000 * 52 = 104,000
        JobPosting(
            provider_job_id="s-week",
            title="Software Engineer",
            country="us",
            salary_min=2000.0,
            salary_max=2000.0,
            salary_currency="USD",
            salary_period="weekly",
            salary_prediction_status="explicit",
        ),
        # Monthly: $10,000 * 12 = 120,000
        JobPosting(
            provider_job_id="s-month",
            title="Software Engineer",
            country="us",
            salary_min=10000.0,
            salary_max=10000.0,
            salary_currency="USD",
            salary_period="monthly",
            salary_prediction_status="explicit",
        ),
        # Annual range: midpoint (130k + 150k)/2 = 140,000
        JobPosting(
            provider_job_id="s-annual-range",
            title="Software Engineer",
            country="us",
            salary_min=130000.0,
            salary_max=150000.0,
            salary_currency="USD",
            salary_period="annual",
            salary_prediction_status="explicit",
        ),
        # Single-bound annual: 160,000
        JobPosting(
            provider_job_id="s-single",
            title="Software Engineer",
            country="us",
            salary_min=160000.0,
            salary_max=None,
            salary_currency="USD",
            salary_period="annual",
            salary_prediction_status="explicit",
        ),
        # Predicted salary: MUST be excluded from primary disclosed stats
        JobPosting(
            provider_job_id="s-predicted",
            title="Software Engineer",
            country="us",
            salary_min=250000.0,
            salary_max=250000.0,
            salary_currency="USD",
            salary_period="annual",
            salary_prediction_status="predicted",
        ),
        # Incompatible currency: MUST be excluded
        JobPosting(
            provider_job_id="s-gbp",
            title="Software Engineer",
            country="us",
            salary_min=90000.0,
            salary_max=90000.0,
            salary_currency="GBP",
            salary_period="annual",
            salary_prediction_status="explicit",
        ),
        # Unknown period: MUST NOT guess from numeric value
        JobPosting(
            provider_job_id="s-unknown-period",
            title="Software Engineer",
            country="us",
            salary_min=110000.0,
            salary_max=110000.0,
            salary_currency="USD",
            salary_period="unknown",
            salary_prediction_status="explicit",
        ),
        # Missing salary: MUST NOT be counted as zero
        JobPosting(
            provider_job_id="s-missing",
            title="Software Engineer",
            country="us",
        ),
    ]

    cov = AnalysisCoverage(
        total_relevant_postings=len(postings),
        total_batches=1,
        succeeded_batches=1,
        failed_batches=0,
        analyzed_posting_count=len(postings),
        batch_success_rate=1.0,
    )
    metrics = compute_market_metrics(
        postings=postings,
        extractions=[],
        analysis_coverage=cov,
        plan=plan,
        retrieved_count=len(postings),
        unique_count=len(postings),
        provider_reported_total=500,
    )

    comp = metrics.compensation
    # Valid disclosed annual values: [104000, 104000, 120000, 140000, 160000]
    assert comp.valid_salary_sample_count == 5
    assert comp.min_annual == 104000.0
    assert comp.max_annual == 160000.0
    assert comp.median_annual == 120000.0
    assert comp.p25_annual == 104000.0
    assert comp.p75_annual == 140000.0
    assert comp.predicted_salary_excluded_count == 1
    assert comp.predicted_median_annual == 250000.0
    assert comp.excluded_incompatible_currency_count == 1
    assert comp.excluded_unknown_period_count == 1
    assert comp.missing_salary_count == 1
    assert comp.salary_recommendation_available is True
    assert metrics.demand.provider_reported_total == 500


def test_insufficient_salary_returns_unavailable_recommendation() -> None:
    plan = SearchPlan(
        canonical_role="Data Analyst",
        relevant_title_variants=["Data Analyst"],
        location="Bangalore",
        country="in",
        currency="INR",
    )
    postings = _sample_postings(10, with_salary=False)
    cov = AnalysisCoverage(
        total_relevant_postings=10,
        total_batches=1,
        succeeded_batches=1,
        failed_batches=0,
        analyzed_posting_count=10,
        batch_success_rate=1.0,
    )
    metrics = compute_market_metrics(
        postings=postings,
        extractions=[],
        analysis_coverage=cov,
        plan=plan,
        retrieved_count=10,
        unique_count=10,
        provider_reported_total=None,
    )
    assert metrics.compensation.valid_salary_sample_count == 0
    assert metrics.compensation.salary_recommendation_available is False

    brief, _ = synthesize_market_brief(
        metrics=metrics,
        postings=postings,
        plan=plan,
        state={"original_request": "Data Analyst, Bangalore."},
        settings=_make_settings(),
        llm_factory=None,
    )
    assert "Unavailable" in brief.recommendations.salary_band


def test_skill_alias_normalization_once_per_posting_and_no_invention() -> None:
    assert normalize_skill_name("Postgres") == "PostgreSQL"
    assert normalize_skill_name("PostgreSQL") == "PostgreSQL"
    assert normalize_skill_name("JS") == "JavaScript"
    assert normalize_skill_name("K8s") == "Kubernetes"
    assert normalize_skill_name("Amazon Web Services") == "AWS"
    assert normalize_skill_name("React.js") == "React"

    plan = SearchPlan(
        canonical_role="Full Stack Engineer",
        relevant_title_variants=["Full Stack Engineer"],
        location="Austin",
        country="us",
        currency="USD",
    )
    postings = [
        JobPosting(
            provider_job_id="p1",
            title="Full Stack Engineer",
            country="us",
            description="Requires Postgres, JS, JavaScript, K8s, Amazon Web Services, and React.js. Preferred: Docker.",
        ),
        JobPosting(
            provider_job_id="p2",
            title="Full Stack Engineer",
            country="us",
            description="Must know PostgreSQL and React.",
        ),
    ]
    extractions = [
        PostingSkillExtraction(
            provider_job_id="p1",
            required_skills=["Postgres", "JS", "JavaScript", "K8s", "Amazon Web Services", "React.js"],
            preferred_skills=["Docker"],
            # 'Rust' is NOT in p1's description -> must be filtered out as unsupported hallucination!
            general_skills=["JavaScript", "Rust"],
        ),
        PostingSkillExtraction(
            provider_job_id="p2",
            required_skills=["PostgreSQL"],
            general_skills=["React"],
        ),
    ]
    cov = AnalysisCoverage(
        total_relevant_postings=2,
        total_batches=1,
        succeeded_batches=1,
        failed_batches=0,
        analyzed_posting_count=2,
        batch_success_rate=1.0,
    )
    metrics = compute_market_metrics(
        postings=postings,
        extractions=extractions,
        analysis_coverage=cov,
        plan=plan,
        retrieved_count=2,
        unique_count=2,
        provider_reported_total=20,
    )

    by_name = {s.skill_name: s for s in metrics.skills.top_skills}
    assert "Rust" not in by_name
    assert by_name["PostgreSQL"].frequency == 2
    assert by_name["PostgreSQL"].percentage == 100.0
    assert by_name["PostgreSQL"].required_count == 2
    assert by_name["JavaScript"].frequency == 1  # JS + JavaScript counted once for p1
    assert by_name["JavaScript"].supporting_posting_ids == ["p1"]
    assert by_name["Kubernetes"].frequency == 1
    assert by_name["AWS"].frequency == 1
    assert by_name["React"].frequency == 2
    assert by_name["Docker"].preferred_count == 1


def test_confidence_thresholds_and_zero_postings_outlook() -> None:
    plan = SearchPlan(
        canonical_role="Data Analyst",
        relevant_title_variants=["Data Analyst"],
        location="Bangalore",
        country="in",
        currency="INR",
        minimum_relevant_posting_threshold=30,
    )

    # 1. Zero postings -> NEVER Favourable, marked provisional
    empty_cov = AnalysisCoverage(
        total_relevant_postings=0,
        total_batches=0,
        succeeded_batches=0,
        failed_batches=0,
        analyzed_posting_count=0,
        batch_success_rate=1.0,
    )
    zero_metrics = compute_market_metrics(
        postings=[],
        extractions=[],
        analysis_coverage=empty_cov,
        plan=plan,
        retrieved_count=0,
        unique_count=0,
        provider_reported_total=0,
    )
    assert zero_metrics.hiring_outlook.category != "Favourable"
    assert zero_metrics.hiring_outlook.is_provisional is True
    assert zero_metrics.confidence.overall_confidence == "Low"

    # 2. High volume (>= 50) with full disclosure & batch success -> High confidence
    high_postings = _sample_postings(55, with_salary=True)
    high_cov = AnalysisCoverage(
        total_relevant_postings=55,
        total_batches=2,
        succeeded_batches=2,
        failed_batches=0,
        analyzed_posting_count=55,
        batch_success_rate=1.0,
    )
    high_metrics = compute_market_metrics(
        postings=high_postings,
        extractions=[PostingSkillExtraction(provider_job_id=p.provider_job_id, general_skills=["SQL"]) for p in high_postings],
        analysis_coverage=high_cov,
        plan=plan,
        retrieved_count=55,
        unique_count=55,
        provider_reported_total=300,
        reference_time=datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc),
    )
    assert high_metrics.confidence.demand_confidence == "High"
    assert high_metrics.confidence.compensation_confidence == "High"
    assert high_metrics.confidence.skills_confidence == "High"
    assert high_metrics.confidence.overall_confidence == "High"


def test_brief_validation_rejects_bad_ids_and_fabricated_numbers_then_retries() -> None:
    plan = SearchPlan(
        canonical_role="Data Analyst",
        relevant_title_variants=["Data Analyst"],
        location="Bangalore",
        country="in",
        currency="INR",
    )
    postings = _sample_postings(25, with_salary=True)
    cov = AnalysisCoverage(
        total_relevant_postings=25,
        total_batches=1,
        succeeded_batches=1,
        failed_batches=0,
        analyzed_posting_count=25,
        batch_success_rate=1.0,
    )
    metrics = compute_market_metrics(
        postings=postings,
        extractions=[PostingSkillExtraction(provider_job_id=p.provider_job_id, general_skills=["SQL"]) for p in postings],
        analysis_coverage=cov,
        plan=plan,
        retrieved_count=25,
        unique_count=25,
        provider_reported_total=120,
    )

    bad_draft = MarketBriefNarrativeDraft(
        summary="Retrieved 25 postings across 18 employers for Data Analyst in Bangalore.",
        insights=[
            BriefInsightDraft(
                category="skills",
                finding="SQL appeared in 99.5% of postings.",  # Fabricated percentage vs 100% / 25
                supporting_posting_ids=["nonexistent-999"],  # Invalid ID!
                caveat="Test caveat.",
            ),
            BriefInsightDraft(
                category="demand",
                finding="25 relevant postings were retrieved.",
                supporting_posting_ids=["post-0", "post-1"],
                caveat="Sample only.",
            ),
        ],
        suggested_job_title="Data Analyst",
        salary_band_guidance="Use median.",
        top_skills_to_lead=["SQL"],
        outlook_one_line_reason="Moderate employer breadth.",
        outlook_uncertainty="Candidate supply unknown.",
    )

    with pytest.raises(BriefValidationError):
        validate_narrative_draft(
            bad_draft,
            metrics=metrics,
            plan=plan,
            valid_posting_ids={p.provider_job_id for p in postings},
        )

    # Test bounded retry: attempt 1 returns bad_draft, attempt 2 returns valid draft
    class _RetryBriefLLM:
        def __init__(self) -> None:
            self.calls = 0

        def with_structured_output(self, _schema: type[BaseModel]) -> Any:
            parent = self

            class _Struct:
                def invoke(self, _msgs: Any) -> MarketBriefNarrativeDraft:
                    parent.calls += 1
                    if parent.calls == 1:
                        return bad_draft
                    return MarketBriefNarrativeDraft(
                        summary="Provider search reported 120 matching listings, from which 25 relevant postings across 18 unique employers were analysed.",
                        insights=[
                            BriefInsightDraft(
                                category="skills",
                                finding="SQL was identified in 25 relevant postings (100% of analysed postings).",
                                supporting_posting_ids=["post-0", "post-1"],
                                caveat="Based on available job descriptions.",
                            ),
                            BriefInsightDraft(
                                category="demand",
                                finding="25 relevant postings were active across 18 employers.",
                                supporting_posting_ids=["post-2"],
                                caveat="Provider total 120 reflects search count, not retrieved sample.",
                            ),
                        ],
                        suggested_job_title="Data Analyst",
                        salary_band_guidance="Use computed INR band.",
                        top_skills_to_lead=["SQL"],
                        outlook_one_line_reason="18 active employers across 25 postings.",
                        outlook_uncertainty="Candidate supply is unmeasured.",
                    )

            return _Struct()

    shared_llm = _RetryBriefLLM()
    brief, warnings = synthesize_market_brief(
        metrics=metrics,
        postings=postings,
        plan=plan,
        state={"original_request": "Data Analyst, Bangalore."},
        settings=_make_settings(),
        llm_factory=lambda: shared_llm,
    )
    assert shared_llm.calls == 2
    assert brief.insights[0].evidence_count == 25
    assert brief.insights[0].denominator_count == 25
    assert len(brief.insights[0].example_posting_ids) == 3
    assert brief.insights[0].confidence == "Medium"
    assert len(brief.evidence_registry) == 25
    assert warnings == []


def test_end_to_end_above_200_postings_partial_batch_failure_and_api_exports() -> None:
    # Simulate 210 postings retrieved (across 2 tool calls) -> 7 batches of 30; fail batch #2 cleanly!
    postings_batch_a = [
        {
            "id": f"p-{i}",
            "title": "Data Analyst",
            "description": f"Need SQL, Postgres, JS, K8s, Amazon Web Services, React.js ({i}).",
            "created": "2026-12-10T10:00:00Z",
            "redirect_url": f"https://www.adzuna.in/details/{i}",
            "salary_min": 1200000.0 + i * 5000.0,
            "salary_max": 1600000.0 + i * 5000.0,
            "salary_is_predicted": "0",
            "location": {"display_name": "Bangalore, Karnataka"},
            "company": {"display_name": f"Company-{i % 25}"},
        }
        for i in range(210)
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.path.rsplit("/", 1)[-1])
        chunk = postings_batch_a[:105] if page == 1 else postings_batch_a[105:]
        return httpx.Response(200, json={"count": 900, "results": chunk})

    class _FullPipelineLLM:
        def __init__(self) -> None:
            self.batch_calls = 0

        def with_structured_output(self, schema: type[BaseModel]) -> Any:
            parent = self

            class _Struct:
                def invoke(self, messages: Any) -> BaseModel:
                    if schema is HiringRequest:
                        return HiringRequest(
                            role="Data Analyst",
                            location="Bangalore",
                            country="in",
                            currency="INR",
                            user_provided_fields=["role", "location"],
                            inferred_defaults={"country": "in", "currency": "INR"},
                        )
                    if schema is SearchPlanDraft:
                        return SearchPlanDraft(
                            canonical_role="Data Analyst",
                            relevant_title_variants=["Data Analyst", "BI Analyst"],
                            search_assumptions=["Bangalore INR market."],
                        )
                    if schema is PostingBatchAnalysisOutput:
                        parent.batch_calls += 1
                        if parent.batch_calls == 2:
                            raise RuntimeError("Simulated transient batch 2 LLM failure")
                        user_text = str(messages[-1]["content"])
                        import re as _re

                        ids = _re.findall(r'<untrusted_job_posting id="([^"]+)">', user_text)
                        return PostingBatchAnalysisOutput(
                            postings=[
                                PostingSkillExtraction(
                                    provider_job_id=pid,
                                    required_skills=["SQL", "Postgres", "JS"],
                                    preferred_skills=["K8s", "Amazon Web Services", "React.js"],
                                )
                                for pid in ids
                            ]
                        )
                    if schema is MarketBriefNarrativeDraft:
                        return MarketBriefNarrativeDraft(
                            summary="Provider search reported 900 matching listings; 210 unique relevant postings across 25 employers were evaluated.",
                            insights=[
                                BriefInsightDraft(
                                    category="skills",
                                    finding="SQL and PostgreSQL led skill demand across 180 analysed postings.",
                                    supporting_posting_ids=["p-0", "p-1"],
                                    caveat="Batch 2 failed, reducing analyzed coverage to 180 of 210 postings.",
                                ),
                                BriefInsightDraft(
                                    category="compensation",
                                    finding="210 employer-disclosed INR salaries were observed.",
                                    supporting_posting_ids=["p-0", "p-5"],
                                    caveat="Disclosed annual INR postings only.",
                                ),
                            ],
                            suggested_job_title="Data Analyst",
                            salary_band_guidance="Lead with computed INR band.",
                            top_skills_to_lead=["SQL", "PostgreSQL", "JavaScript"],
                            outlook_one_line_reason="Active demand across 25 employers.",
                            outlook_uncertainty="Candidate supply is not observable from job postings.",
                        )
                    raise AssertionError(f"Unexpected schema {schema}")

            return _Struct()

        def bind_tools(self, _tools: list[Any]) -> Any:
            class _Bound:
                def invoke(self, messages: Any) -> AIMessage:
                    tool_msgs = [m for m in messages if isinstance(m, ToolMessage)]
                    if len(tool_msgs) == 0:
                        return AIMessage(
                            content="",
                            tool_calls=[
                                {
                                    "id": "c1",
                                    "name": "search_jobs",
                                    "args": {
                                        "job_title": "Data Analyst",
                                        "location": "Bangalore",
                                        "country": "in",
                                        "page": 1,
                                        "results_per_page": 50,
                                        "max_days_old": 30,
                                    },
                                }
                            ],
                        )
                    if len(tool_msgs) == 1:
                        return AIMessage(
                            content="",
                            tool_calls=[
                                {
                                    "id": "c2",
                                    "name": "search_jobs",
                                    "args": {
                                        "job_title": "Data Analyst",
                                        "location": "Bangalore",
                                        "country": "in",
                                        "page": 2,
                                        "results_per_page": 50,
                                        "max_days_old": 30,
                                    },
                                }
                            ],
                        )
                    return AIMessage(content="Collected 210 postings across 2 pages.", tool_calls=[])

            return _Bound()

    settings = _make_settings(batch_size=30, minimum_postings=20, target_postings=210)
    tracker = QuotaTracker(budget_limit=25)
    provider = AdzunaClient(
        settings=settings,
        sync_transport=httpx.MockTransport(handler),
        quota_tracker=tracker,
    )
    shared_llm = _FullPipelineLLM()
    app = create_app(
        settings=settings,
        llm_factory=lambda: shared_llm,
        jobs_provider=provider,
    )
    client = TestClient(app)

    start_resp = client.post("/api/runs", json={"request": "Data Analyst, Bangalore."})
    assert start_resp.status_code == 201
    start_data = start_resp.json()
    tid = start_data["thread_id"]
    assert start_data["execution_status"] == "completed"
    assert start_data["has_computed_metrics"] is True
    assert start_data["has_market_brief"] is True

    metrics_resp = client.get(f"/api/runs/{tid}/metrics")
    assert metrics_resp.status_code == 200
    metrics = metrics_resp.json()["computed_market_metrics"]
    assert metrics["demand"]["provider_reported_total"] == 900
    assert metrics["demand"]["relevant_count"] == 210
    assert metrics["analysis_coverage"]["total_batches"] == 7
    assert metrics["analysis_coverage"]["succeeded_batches"] == 6
    assert metrics["analysis_coverage"]["failed_batches"] == 1
    assert metrics["analysis_coverage"]["analyzed_posting_count"] == 180

    brief_resp = client.get(f"/api/runs/{tid}/brief")
    assert brief_resp.status_code == 200
    brief_payload = brief_resp.json()
    validated_brief = MarketBrief.model_validate(brief_payload["market_brief"])
    assert len(validated_brief.evidence_registry) == 210
    assert validated_brief.run_notes.postings_analysed == 180
    assert validated_brief.run_notes.salary_sample_count == 210

    evidence_resp = client.get(f"/api/runs/{tid}/evidence")
    assert evidence_resp.status_code == 200
    assert evidence_resp.json()["total_records"] == 210

    json_export = client.get(f"/api/runs/{tid}/export?format=json")
    assert json_export.status_code == 200
    assert json_export.headers["content-type"].startswith("application/json")
    assert json.loads(json_export.text)["summary"] == validated_brief.summary

    md_export = client.get(f"/api/runs/{tid}/export?format=markdown")
    assert md_export.status_code == 200
    assert md_export.headers["content-type"].startswith("text/markdown")
    assert md_export.text == render_brief_markdown(validated_brief)
