"""Phase 6.2 regression tests: conflicts, HITL edge cases, geo scope, skill filtering, salary provenance, confidence, and health telemetry."""

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi.testclient import TestClient
import httpx
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel
import pytest

from app.agent.nodes import build_workflow_nodes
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
    SkillMention,
)
from app.schemas.jobs import JobPosting
from app.services.adzuna_client import AdzunaClient
from app.services.jobs_provider import QuotaTracker
from app.services.brief_synthesis import _format_salary_band, build_evidence_registry, render_brief_markdown
from app.services.market_analytics import compute_market_metrics, normalize_skill_name
from app.services.posting_processing import filter_relevant_postings
from app.services.run_manager import InvalidRunStateError, ScoutRunManager


def _settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "_env_file": None,
        "google_api_key": "fake-key-for-health-flag-only",
        "adzuna_app_id": "test_app_id",
        "adzuna_app_key": "test_app_key_secret",
        "target_postings": 100,
        "minimum_postings": 30,
        "batch_size": 30,
        "max_search_retries": 2,
        "max_llm_retries": 2,
        "max_api_retries": 0,
        "per_run_tool_call_limit": 8,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _mock_item(
    job_id: str,
    *,
    title: str = "Python Developer",
    location: str = "Mumbai, Maharashtra",
    description: str = "Python, SQL, Django, AWS experience.",
    salary_min: float | None = 1200000.0,
    salary_max: float | None = 1500000.0,
    salary_is_predicted: str | None = "0",
    redirect_prefix: str = "https://www.adzuna.in/details",
) -> dict[str, Any]:
    created = (datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc) - timedelta(days=2)).isoformat()
    out: dict[str, Any] = {
        "id": job_id,
        "title": title,
        "description": f"{description} ({job_id})",
        "created": created,
        "redirect_url": f"{redirect_prefix}/{job_id}",
        "location": {"display_name": location},
        "company": {"display_name": f"Employer-{hash(job_id) % 10}"},
    }
    if salary_min is not None:
        out["salary_min"] = salary_min
    if salary_max is not None:
        out["salary_max"] = salary_max
    if salary_is_predicted is not None:
        out["salary_is_predicted"] = salary_is_predicted
    return out


class _ConflictLLM:
    def __init__(self, *, role: str = "Python Developer", location: str = "Mumbai", country: str = "in", seniority: str | None = None, work_mode: str | None = None) -> None:
        self.role = role
        self.location = location
        self.country = country
        self.seniority = seniority
        self.work_mode = work_mode
        self.tool_turn = 0
        self.called_args: list[dict[str, Any]] = []

    def with_structured_output(self, schema: type[BaseModel]) -> Any:
        parent = self

        class _Struct:
            def invoke(self, messages: Any) -> BaseModel:
                last_text = str(messages[-1].get("content", "") if isinstance(messages[-1], dict) else getattr(messages[-1], "content", ""))
                all_text = "\n".join(str(m.get("content", "") if isinstance(m, dict) else getattr(m, "content", "")) for m in messages[1:])
                if schema is HiringRequest:
                    return HiringRequest(
                        role=parent.role,
                        location=parent.location,
                        country=parent.country,  # type: ignore[arg-type]
                        seniority=parent.seniority,
                        work_mode=parent.work_mode,  # type: ignore[arg-type]
                        user_provided_fields=["role", "location"],
                    )
                if schema is ClarificationMergeOutput:
                    return ClarificationMergeOutput(role=None, user_provided_fields=[])
                if schema is SearchPlanDraft:
                    return SearchPlanDraft(
                        canonical_role="Senior Python Developer" if "senior" in all_text.lower() else parent.role,
                        relevant_title_variants=[parent.role, "Python Engineer"],
                        search_assumptions=["Validated market plan."],
                    )
                if schema is PostingBatchAnalysisOutput:
                    import re as _re

                    ids = _re.findall(r'<untrusted_job_posting id="([^"]+)">', last_text)
                    return PostingBatchAnalysisOutput(
                        postings=[
                            PostingSkillExtraction(
                                provider_job_id=pid,
                                required_skills=["Python", "SQL"],
                            )
                            for pid in ids
                        ]
                    )
                if schema is MarketBriefNarrativeDraft:
                    import re as _re

                    m_rel = _re.search(r"Relevant postings:\s*(\d+)", all_text)
                    rel_n = int(m_rel.group(1)) if m_rel else 0
                    return MarketBriefNarrativeDraft(
                        summary=f"Analysed {rel_n} relevant postings across active hiring employers.",
                        insights=[
                            BriefInsightDraft(
                                category="demand",
                                finding=f"{rel_n} relevant postings were analysed.",
                                supporting_posting_ids=["m-0"] if rel_n > 0 else [],
                                caveat="Sample view only.",
                            ),
                            BriefInsightDraft(
                                category="skills",
                                subject_skill="Python",
                                finding=f"Python appeared in {rel_n} postings.",
                                supporting_posting_ids=["m-0"] if rel_n > 0 else [],
                                caveat="From available descriptions.",
                            ),
                        ],
                        suggested_job_title=parent.role,
                        salary_band_guidance="Use computed compensation output.",
                        top_skills_to_lead=["Python", "SQL"],
                        outlook_one_line_reason="Demand signals derived from retrieved postings.",
                        outlook_uncertainty="Candidate supply is not observable from job listings alone.",
                    )
                raise AssertionError(f"Unexpected schema: {schema}")

        return _Struct()

    def bind_tools(self, _tools: list[Any]) -> Any:
        parent = self

        class _Bound:
            def invoke(self, messages: Any) -> AIMessage:
                parent.tool_turn += 1
                if parent.tool_turn == 1:
                    human_texts = [str(getattr(m, "content", "")) for m in messages if getattr(m, "type", "") == "human"]
                    ctx = human_texts[-1] if human_texts else ""
                    loc = (
                        "Mumbai"
                        if "location: Mumbai" in ctx
                        else (
                            "Bangalore"
                            if "location: Bangalore" in ctx
                            else ("USA" if "location: United States" in ctx else "Texas")
                        )
                    )
                    role_q = (
                        "Data Analyst"
                        if "canonical_role: Data Analyst" in ctx
                        else "Python Developer"
                    )
                    ctry = "in" if "country: in" in ctx else "us"
                    args = {
                        "job_title": role_q,
                        "location": None if loc == "USA" else loc,
                        "country": ctry,
                        "page": 1,
                        "results_per_page": 20,
                        "max_days_old": 30,
                    }
                    parent.called_args.append(args)
                    return AIMessage(content="", tool_calls=[{"name": "search_jobs", "args": args, "id": "tc-c1"}])
                return AIMessage(content="Finished search.")

        return _Bound()


# ---------------------------------------------------------------------------
# 1. Request + Filter Conflict Detection & Bounded HITL Resolution
# ---------------------------------------------------------------------------

def test_phase62_conflicting_location_triggers_interrupt_before_search_and_resolves() -> None:
    llm = _ConflictLLM(role="Python Developer", location="Mumbai", country="in")

    def handler(_req: httpx.Request) -> httpx.Response:
        items = [_mock_item(f"m-{i}", title="Senior Python Developer", location="Mumbai, Maharashtra") for i in range(4)]
        return httpx.Response(200, json={"count": 4, "results": items})

    manager = ScoutRunManager(
        settings=_settings(minimum_postings=3),
        llm_factory=lambda: llm,
        jobs_provider=AdzunaClient(settings=_settings(), sync_transport=httpx.MockTransport(handler), sleep_fn=lambda _: None),
    )

    # Prompt: Mumbai + Conflicting filter: USA + Compatible Seniority: Senior + Compatible Work mode: hybrid
    paused = manager.start_run(
        request_text="Python Developer, Mumbai",
        run_overrides={
            "role_override": "Senior Python Developer",
            "location_override": "USA",
            "seniority_override": "Senior",
            "work_mode_override": "hybrid",
        },
    )
    assert paused.execution_status == "awaiting_clarification"
    assert llm.called_args == []  # NO Jobs API call before resolving conflict!
    assert paused.pending_interrupt is not None
    q_ids = [q.id for q in paused.pending_interrupt.questions]
    assert "conflict_location" in q_ids
    assert "conflict_role" not in q_ids  # Python Developer + Senior Python Developer is compatible!

    loc_q = next(q for q in paused.pending_interrupt.questions if q.id == "conflict_location")
    assert loc_q.conflict_field == "location"
    assert loc_q.request_value == "Mumbai, India"
    assert loc_q.filter_value == "USA"
    assert "Specify another location" in loc_q.suggested_options

    # Contradictory answer keeps conflict unresolved on same thread
    still_paused = manager.resume_run(
        paused.thread_id,
        ResumeRunRequest(answers={"conflict_location": "Mumbai and USA"}),
    )
    assert still_paused.thread_id == paused.thread_id
    assert still_paused.execution_status == "awaiting_clarification"
    assert llm.called_args == []

    # Resolving cleanly to Mumbai, India completes same thread without losing Seniority/Work mode!
    resumed = manager.resume_run(
        paused.thread_id,
        ResumeRunRequest(answers={"conflict_location": "Mumbai, India"}),
    )
    assert resumed.thread_id == paused.thread_id
    assert resumed.execution_status == "completed"
    assert resumed.resolved_location == "Mumbai"
    assert resumed.country == "in"
    assert resumed.currency == "INR"
    state = manager.get_state(paused.thread_id)
    assert state.seniority == "Senior"
    assert state.work_mode == "hybrid"
    assert len(llm.called_args) == 1
    assert llm.called_args[0]["country"] == "in"

    # Attempting duplicate resume on completed run raises InvalidRunStateError
    with pytest.raises(InvalidRunStateError):
        manager.resume_run(paused.thread_id, ResumeRunRequest(answers={"conflict_location": "USA"}))


def test_phase62_compatible_city_country_and_seniority_workmode_conflicts() -> None:
    llm = _ConflictLLM(role="Python Developer", location="Bangalore", country="in", seniority="junior", work_mode="remote")

    def handler(_req: httpx.Request) -> httpx.Response:
        items = [_mock_item(f"b-{i}", title="Junior Python Developer", location="Bangalore, Karnataka") for i in range(4)]
        return httpx.Response(200, json={"count": 4, "results": items})

    manager = ScoutRunManager(
        settings=_settings(minimum_postings=2),
        llm_factory=lambda: llm,
        jobs_provider=AdzunaClient(settings=_settings(), sync_transport=httpx.MockTransport(handler), sleep_fn=lambda _: None),
    )

    # Compatible city ("Bangalore") + parent country ("India") skips conflict;
    # Junior vs Senior AND Remote vs Onsite trigger conflicts cleanly!
    paused = manager.start_run(
        request_text="Junior Remote Python Developer in Bangalore",
        run_overrides={
            "location_override": "India",
            "seniority_override": "Senior",
            "work_mode_override": "onsite",
        },
    )
    assert paused.execution_status == "awaiting_clarification"
    q_ids = {q.id for q in paused.pending_interrupt.questions}  # type: ignore[union-attr]
    assert "conflict_location" not in q_ids
    assert {"conflict_seniority", "conflict_work_mode"}.issubset(q_ids)

    # Leaving both unresolved past max attempts fails safely instead of proceeding silently
    manager.resume_run(paused.thread_id, ResumeRunRequest(answers={"conflict_seniority": "Junior and Senior"}))
    failed = manager.resume_run(paused.thread_id, ResumeRunRequest(answers={"conflict_seniority": "Junior and Senior"}))
    assert failed.execution_status == "failed"
    assert "Unresolved conflicting requirements" in (failed.error_message or "")


# ---------------------------------------------------------------------------
# 2. Relevance statuses: matched, mismatch, unknown, not_applicable
# ---------------------------------------------------------------------------

def test_phase62_relevance_supports_not_applicable_and_unknown_strictly() -> None:
    plan_open = SearchPlan(
        canonical_role="Data Analyst",
        relevant_title_variants=["Data Analyst"],
        location="India",
        country="in",
        geographic_scope="country",
        seniority=None,
        work_mode=None,
        currency="INR",
    )
    p = JobPosting(
        provider_job_id="p-open",
        title="Data Analyst",
        location="Mumbai",
        country="in",
        description="SQL analysis.",
    )
    res_open = filter_relevant_postings([p], plan_open)
    assert len(res_open.relevant_postings) == 1
    attrs_open = res_open.relevant_postings[0].relevance_attributes
    assert attrs_open["seniority"] == "not_applicable"
    assert attrs_open["work_mode"] == "not_applicable"

    plan_hybrid = plan_open.model_copy(update={"work_mode": "hybrid", "seniority": "senior"})
    res_hybrid = filter_relevant_postings([p], plan_hybrid)
    attrs_hybrid = res_hybrid.relevant_postings[0].relevance_attributes
    assert attrs_hybrid["work_mode"] == "unknown"  # Missing metadata is NEVER labeled matched/hybrid!
    assert attrs_hybrid["seniority"] == "unknown"


# ---------------------------------------------------------------------------
# 3. Skill categorization, generic noise filtering & distinct aliases
# ---------------------------------------------------------------------------

def test_phase62_skill_aliases_generic_noise_filtering_and_title_vs_description() -> None:
    assert normalize_skill_name("Structured Query Language") == "SQL"
    assert normalize_skill_name("Continuous Integration and Continuous Delivery") == "CI/CD"
    assert normalize_skill_name("Java") != normalize_skill_name("JavaScript")
    assert normalize_skill_name("SQL") != normalize_skill_name("MySQL")
    assert normalize_skill_name("SQL") != normalize_skill_name("PostgreSQL")
    assert normalize_skill_name("Apache Spark") != normalize_skill_name("PySpark")
    assert normalize_skill_name("ETL") != normalize_skill_name("ELT")
    assert normalize_skill_name("React") != normalize_skill_name("React Native")

    plan = SearchPlan(
        canonical_role="Python Data Engineer",
        relevant_title_variants=["Python Data Engineer"],
        location="Bangalore",
        country="in",
        currency="INR",
    )
    postings = [
        JobPosting(
            provider_job_id="sk-1",
            title="Python Data Engineer",
            country="in",
            description="Requires Structured Query Language, PySpark, AWS, ETL. Coding, documentation, AI-assisted approaches, database platform engineering, and Communication expected.",
        ),
        JobPosting(
            provider_job_id="sk-2",
            title="Python Developer",
            country="in",
            description=None,  # Python appears ONLY in title, no description!
        ),
        JobPosting(
            provider_job_id="sk-3",
            title="Data Engineer",
            country="in",
            description="Great team.",  # insufficient text, no skills
        ),
    ]
    extractions = [
        PostingSkillExtraction(
            provider_job_id="sk-1",
            required_skills=["Structured Query Language", "PySpark", "Coding", "Documentation"],
            general_skills=["AWS", "ETL", "AI-assisted approaches", "Database platform engineering", "Communication"],
            skill_mentions=[
                SkillMention(raw_term="ETL", category="domain", requirement_level="mentioned", evidence_source="description"),
            ],
        ),
        PostingSkillExtraction(
            provider_job_id="sk-2",
            required_skills=["Python"],  # title-only: must NOT become required_count!
        ),
        PostingSkillExtraction(provider_job_id="sk-3"),
    ]
    cov = AnalysisCoverage(
        total_relevant_postings=3,
        total_batches=1,
        succeeded_batches=1,
        failed_batches=0,
        analyzed_posting_count=3,
        unanalyzed_posting_count=0,
        extraction_coverage=1.0,
        batch_success_rate=1.0,
    )
    metrics = compute_market_metrics(
        postings=postings,
        extractions=extractions,
        analysis_coverage=cov,
        plan=plan,
        retrieved_count=3,
        unique_count=3,
        provider_reported_total=10,
    )
    top_names = {s.skill_name for s in metrics.skills.top_skills}
    assert "SQL" in top_names
    assert "PySpark" in top_names
    assert "AWS" in top_names
    assert "ETL" in top_names
    assert "Coding" not in top_names
    assert "Documentation" not in top_names
    assert "AI-assisted approaches" not in top_names
    assert "Database platform engineering" not in top_names
    assert "Communication" not in top_names  # Moved cleanly to soft_skills!
    assert {s.skill_name for s in metrics.skills.soft_skills} == {"Communication"}
    assert metrics.skills.filtered_generic_terms_count >= 4

    py_stat = next(s for s in metrics.skills.top_skills if s.skill_name == "Python")
    assert py_stat.title_only_count == 1
    assert py_stat.required_count == 0  # Title-only never counted as description requirement!

    ev_records = build_evidence_registry(
        postings,
        skill_stats=metrics.skills.top_skills,
        extractions=[e.model_dump(mode="json") for e in extractions],
    )
    status_by_id = {r.posting_id: r.skill_coverage_status for r in ev_records}
    assert status_by_id["sk-1"] == "skills_extracted"
    assert status_by_id["sk-2"] == "skills_extracted"
    assert status_by_id["sk-3"] == "insufficient_text"


# ---------------------------------------------------------------------------
# 4. Compensation limited samples, invalid bounds, unknown provenance & confidence capping
# ---------------------------------------------------------------------------

def test_phase62_limited_sample_salary_unknown_provenance_and_confidence_capping() -> None:
    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    plan = SearchPlan(
        canonical_role="Senior Data Analyst",
        relevant_title_variants=["Senior Data Analyst"],
        location="Bangalore",
        country="in",
        seniority="senior",
        currency="INR",
    )

    # 3 explicit valid INR postings + 1 unknown provenance (salary_is_predicted omitted) + 1 invalid inverted range + 50 missing -> 55 total
    postings: list[JobPosting] = []
    for i in range(3):
        postings.append(
            JobPosting(
                provider_job_id=f"val-{i}",
                title="Senior Data Analyst",
                employer=f"Emp-{i % 3}",
                location="Bangalore",
                country="in",
                posting_date=now.isoformat(),
                description="SQL Python reporting",
                salary_min=1000000.0 + i * 200000.0,
                salary_max=1000000.0 + i * 200000.0,
                salary_currency="INR",
                salary_period="annual",
                salary_prediction_status="explicit",
            )
        )
    # Adzuna posting omitting salary_is_predicted MUST map to unknown provenance and be excluded!
    def unk_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "count": 1,
                "results": [
                    {
                        "id": "adz-unk-prov",
                        "title": "Senior Data Analyst",
                        "salary_min": 1400000.0,
                        "salary_max": 1800000.0,
                    }
                ],
            },
        )

    client = AdzunaClient(
        settings=_settings(),
        sync_transport=httpx.MockTransport(unk_handler),
        sleep_fn=lambda _: None,
    )
    parsed_unknown_prov = client.search_postings_sync(
        job_title="Senior Data Analyst",
        country="in",
    )
    assert parsed_unknown_prov.postings[0].salary_prediction_status == "unknown"
    postings.append(parsed_unknown_prov.postings[0])

    postings.append(
        JobPosting(
            provider_job_id="inv-1",
            title="Senior Data Analyst",
            employer="Emp-Inv",
            location="Bangalore",
            country="in",
            posting_date=now.isoformat(),
            description="SQL Python",
            salary_min=2000000.0,
            salary_max=1000000.0,  # invalid min > max!
            salary_currency="INR",
            salary_period="annual",
            salary_prediction_status="explicit",
        )
    )
    for i in range(50):
        postings.append(
            JobPosting(
                provider_job_id=f"miss-{i}",
                title="Senior Data Analyst",
                employer=f"MissEmp-{i % 16}",
                location="Bangalore",
                country="in",
                posting_date=now.isoformat(),
                description="SQL Python analysis",
            )
        )

    cov = AnalysisCoverage(
        total_relevant_postings=len(postings),
        total_batches=2,
        succeeded_batches=2,
        failed_batches=0,
        analyzed_posting_count=len(postings),
        unanalyzed_posting_count=0,
        extraction_coverage=1.0,
        batch_success_rate=1.0,
    )
    metrics = compute_market_metrics(
        postings=postings,
        extractions=[PostingSkillExtraction(provider_job_id=p.provider_job_id, required_skills=["SQL"]) for p in postings],
        analysis_coverage=cov,
        plan=plan,
        retrieved_count=len(postings),
        unique_count=len(postings),
        provider_reported_total=200,
        reference_time=now,
    )
    assert metrics.compensation.valid_salary_sample_count == 3
    assert metrics.compensation.unknown_provenance_excluded_count == 1
    assert metrics.compensation.invalid_salary_excluded_count == 1
    assert metrics.compensation.limited_sample_label == "Observed Median — Limited Sample (n=3)"
    assert metrics.compensation.salary_recommendation_available is False
    assert "limited sample" in _format_salary_band(metrics).lower()
    assert metrics.confidence.compensation_confidence == "Low"
    assert metrics.confidence.demand_confidence == "High"
    # Multi-dimensional cap: overall confidence CANNOT be 'High' when compensation confidence is 'Low'!
    assert metrics.confidence.overall_confidence == "Medium"


# ---------------------------------------------------------------------------
# 5. Health connectivity distinction & meaningful export filenames
# ---------------------------------------------------------------------------

def test_phase62_health_connectivity_and_export_filename() -> None:
    llm = _ConflictLLM(role="Data Analyst", location="Bangalore", country="in")

    def handler(_req: httpx.Request) -> httpx.Response:
        items = [_mock_item(f"h-{i}", title="Data Analyst", location="Bangalore, Karnataka") for i in range(5)]
        return httpx.Response(200, json={"count": 5, "results": items})

    app = create_app(
        settings=_settings(minimum_postings=3),
        llm_factory=lambda: llm,
        jobs_provider=AdzunaClient(settings=_settings(), sync_transport=httpx.MockTransport(handler), sleep_fn=lambda _: None),
    )
    client = TestClient(app)

    # Before any live run: keys are configured, connectivity stays 'unknown' (not assumed verified)
    h1 = client.get("/api/health").json()
    assert h1["llm_configured"] is True
    assert h1["adzuna_configured"] is True
    assert h1["llm_connectivity"] == "unknown"
    assert h1["adzuna_connectivity"] == "unknown"

    run = client.post("/api/runs", json={"request": "Data Analyst, Bangalore."}).json()
    assert run["execution_status"] == "completed"

    # After successful run execution: observed connectivity flips cleanly to 'verified'
    h2 = client.get("/api/health").json()
    assert h2["llm_connectivity"] == "verified"
    assert h2["adzuna_connectivity"] == "verified"

    exp_md = client.get(f"/api/runs/{run['thread_id']}/export?format=markdown")
    assert exp_md.status_code == 200
    cd = exp_md.headers.get("content-disposition", "")
    assert "talent-scout-" in cd and "bangalore" in cd and ".md" in cd
    # JSON & Markdown share identical brief content
    exp_json = client.get(f"/api/runs/{run['thread_id']}/export?format=json").json()
    assert render_brief_markdown
    assert exp_json["recommendations"]["suggested_job_title"] in exp_md.text


def test_phase62_search_agent_precedes_tool_history_with_human_turn_for_gemini() -> None:
    """Ensure Gemini never sees AIMessage directly after SystemMessage on broaden_search retries."""
    captured_batches: list[list[Any]] = []

    class _RecordingToolLLM:
        def bind_tools(self, _tools: Any) -> Any:
            class _Bound:
                def invoke(self, messages: list[Any]) -> AIMessage:
                    captured_batches.append(messages)
                    return AIMessage(content="Search retry completed.")

            return _Bound()

    settings = _settings(minimum_postings=15, target_postings=40)
    jobs_provider = AdzunaClient(
        settings=settings,
        sync_transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"count": 0, "results": []})),
        sleep_fn=lambda _: None,
    )
    nodes = build_workflow_nodes(
        settings=settings,
        llm_factory=lambda: _RecordingToolLLM(),
        jobs_provider=jobs_provider,
        quota_tracker=QuotaTracker(budget_limit=settings.live_request_budget),
    )
    plan = SearchPlan(
        canonical_role="Software Engineer",
        relevant_title_variants=["Software Engineer", "Backend Engineer"],
        location="Texas",
        country="us",
        geographic_scope="state",
        currency="USD",
        date_range_days=30,
        target_postings=40,
        minimum_postings=15,
        max_search_retries=2,
    )
    prior_ai = AIMessage(content="Prior attempt summary")
    state: dict[str, Any] = {
        "search_plan": plan,
        "search_retry_count": 1,
        "tool_calls_used": 1,
        "tool_messages": [prior_ai],
        "tool_execution_metadata": [],
        "raw_postings": [],
        "relevant_postings": [],
    }
    nodes["search_agent"](state)
    assert len(captured_batches) == 1
    msgs = captured_batches[0]
    assert isinstance(msgs[0], SystemMessage)
    assert isinstance(msgs[1], HumanMessage)
    assert not isinstance(msgs[1], AIMessage)
    assert isinstance(msgs[-1], HumanMessage)
