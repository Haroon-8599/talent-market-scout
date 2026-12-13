"""Phase 3 tests for model-driven search_jobs tool calling, Adzuna errors, deduplication, filtering, and broadening."""

import json
from typing import Any

import httpx
from langchain_core.messages import AIMessage, ToolMessage
import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.schemas.agent import (
    HiringRequest,
    SearchPlan,
    SearchPlanDraft,
)
from app.schemas.brief import (
    MarketBriefNarrativeDraft,
    PostingBatchAnalysisOutput,
    PostingSkillExtraction,
)
from app.schemas.jobs import (
    JobPosting,
    RelevanceClassificationBatch,
    RelevanceClassificationItem,
)
from app.services.adzuna_client import AdzunaAPIError, AdzunaClient
from app.services.jobs_provider import (
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    QuotaExceededError,
    QuotaTracker,
)
from app.services.posting_processing import deduplicate_postings, filter_relevant_postings
from app.services.run_manager import ScoutRunManager
from app.tools.job_search import ToolArgumentValidationError, validate_tool_args_against_plan


def _make_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "_env_file": None,
        "adzuna_app_id": "test_app_id",
        "adzuna_app_key": "test_app_key_secret",
        "target_postings": 40,
        "minimum_postings": 10,
        "search_date_range_days": 30,
        "max_search_retries": 2,
        "max_api_retries": 1,
        "live_request_budget": 25,
        "per_run_tool_call_limit": 6,
    }
    defaults.update(overrides)
    return Settings(**defaults)


class _Phase3TestLLM:
    """Controlled LLM supporting both structured output and model-requested search_jobs calls."""

    def __init__(self, *, repeat_duplicate_query: bool = False) -> None:
        self.repeat_duplicate_query = repeat_duplicate_query
        self.tool_turn_counter = 0

    def with_structured_output(self, schema: type[BaseModel]) -> Any:
        class _Structured:
            def invoke(self, _messages: Any) -> BaseModel:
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
                        relevant_title_variants=[
                            "Data Analyst",
                            "Business Data Analyst",
                            "Analytics Specialist",
                        ],
                        search_assumptions=["Test search plan for Bangalore, India."],
                    )
                if schema is RelevanceClassificationBatch:
                    return RelevanceClassificationBatch(
                        decisions=[
                            RelevanceClassificationItem(
                                provider_job_id="borderline-1",
                                role_compatible=True,
                                reason="Analytics specialist overlaps with Data Analyst core tasks.",
                            )
                        ]
                    )
                if schema is PostingBatchAnalysisOutput:
                    return PostingBatchAnalysisOutput(postings=[])
                if schema is MarketBriefNarrativeDraft:
                    raise RuntimeError("Trigger deterministic grounded fallback in Phase 3 fixture")
                raise AssertionError(f"Unexpected schema: {schema}")

        return _Structured()

    def bind_tools(self, _tools: list[Any]) -> Any:
        parent = self

        class _Bound:
            def invoke(self, messages: Any) -> AIMessage:
                last_msg = messages[-1] if messages else None
                human_text = "\n".join(
                    str(getattr(m, "content", ""))
                    for m in messages
                    if m.__class__.__name__ == "HumanMessage"
                )
                # If last message is already a ToolMessage for this attempt:
                if isinstance(last_msg, ToolMessage):
                    if parent.repeat_duplicate_query and parent.tool_turn_counter == 1:
                        parent.tool_turn_counter += 1
                        return AIMessage(
                            content="",
                            tool_calls=[
                                {
                                    "id": "call_dup",
                                    "name": "search_jobs",
                                    "args": {
                                        "job_title": "Data Analyst",
                                        "location": "Bangalore",
                                        "country": "in",
                                        "page": 1,
                                        "results_per_page": 30,
                                        "max_days_old": 30,
                                    },
                                }
                            ],
                        )
                    return AIMessage(content="Finished search calls for this attempt.", tool_calls=[])

                # Determine current search retry count from HumanMessage context
                retry = 0
                if "Current search_retry_count: 1" in human_text:
                    retry = 1
                elif "Current search_retry_count: 2" in human_text:
                    retry = 2

                parent.tool_turn_counter += 1
                if retry == 0:
                    args = {
                        "job_title": "Data Analyst",
                        "location": "Bangalore",
                        "country": "in",
                        "page": 1,
                        "results_per_page": 30,
                        "max_days_old": 30,
                    }
                elif retry == 1:
                    args = {
                        "job_title": "Business Data Analyst",
                        "location": "Bangalore",
                        "country": "in",
                        "page": 1,
                        "results_per_page": 30,
                        "max_days_old": 30,
                    }
                else:
                    args = {
                        "job_title": "Analytics Specialist",
                        "location": "Bangalore",
                        "country": "in",
                        "page": 1,
                        "results_per_page": 30,
                        "max_days_old": 60,
                    }
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": f"call_r{retry}_{parent.tool_turn_counter}",
                            "name": "search_jobs",
                            "args": args,
                        }
                    ],
                )

        return _Bound()


def _adzuna_item(job_id: str, title: str, *, location: str = "Bangalore, Karnataka", salary_min: float | None = 1200000.0, salary_max: float | None = 1800000.0, predicted: str = "0", employer: str = "Acme Analytics") -> dict[str, Any]:
    return {
        "id": job_id,
        "title": title,
        "description": f"Role {title} working on SQL, dashboards, and analytics ({job_id}).",
        "created": "2026-12-01T10:00:00Z",
        "redirect_url": f"https://www.adzuna.in/details/{job_id}?utm_source=test",
        "salary_min": salary_min,
        "salary_max": salary_max,
        "salary_is_predicted": predicted,
        "contract_time": "full_time",
        "contract_type": "permanent",
        "location": {"display_name": location, "area": ["India", "Karnataka"]},
        "company": {"display_name": employer},
    }


def test_model_driven_tool_execution_normalization_and_quota_tracking() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = {
            "count": 15,
            "mean": 1500000.0,
            "results": [
                _adzuna_item(f"job-{i}", "Data Analyst", predicted="0" if i % 2 == 0 else "1")
                for i in range(10)
            ]
            + [
                {
                    "id": "job-nosal",
                    "title": "Data Analyst",
                    "location": {"display_name": "Bengaluru"},
                    # Missing salary, description, company, contract_time -> must stay None/unknown
                }
            ],
        }
        return httpx.Response(200, json=payload)

    tracker = QuotaTracker(budget_limit=25)
    settings = _make_settings(minimum_postings=10)
    provider = AdzunaClient(
        settings=settings,
        sync_transport=httpx.MockTransport(handler),
        quota_tracker=tracker,
    )
    manager = ScoutRunManager(
        settings=settings,
        llm_factory=_Phase3TestLLM,
        jobs_provider=provider,
        quota_tracker=tracker,
    )

    status = manager.start_run(request_text="Data Analyst, Bangalore.")
    assert status.execution_status == "completed"

    state = manager.get_state(status.thread_id)
    assert state.tool_calls_used == 1
    assert state.search_retry_count == 0
    assert state.raw_posting_count == 11
    assert state.unique_posting_count == 11
    assert state.relevant_posting_count == 11
    assert state.duplicate_count == 0
    assert state.quota_usage["requests_used"] == 1
    assert state.quota_usage["remaining_budget"] == 24
    assert "test_app_key_secret" not in json.dumps(state.model_dump(mode="json"))

    # Inspect missing-attribute preservation directly via provider
    res = provider.search_postings_sync(job_title="Data Analyst", country="in", location="Bangalore")
    nosal = [p for p in res.postings if p.provider_job_id == "job-nosal"][0]
    assert nosal.salary_min is None
    assert nosal.salary_currency is None
    assert nosal.salary_period == "unknown"
    assert nosal.salary_prediction_status == "unknown"
    assert nosal.employer is None

    sal_posting = res.postings[0]
    assert sal_posting.salary_currency == "INR"
    assert sal_posting.salary_period == "annual"
    assert sal_posting.salary_prediction_status == "explicit"


def test_duplicate_query_detection_prevents_redundant_api_calls() -> None:
    http_calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal http_calls
        http_calls += 1
        return httpx.Response(
            200,
            json={"count": 12, "results": [_adzuna_item(f"j-{i}", "Data Analyst") for i in range(12)]},
        )

    tracker = QuotaTracker(budget_limit=25)
    settings = _make_settings(minimum_postings=10)
    provider = AdzunaClient(
        settings=settings,
        sync_transport=httpx.MockTransport(handler),
        quota_tracker=tracker,
    )
    shared_llm = _Phase3TestLLM(repeat_duplicate_query=True)
    manager = ScoutRunManager(
        settings=settings,
        llm_factory=lambda: shared_llm,
        jobs_provider=provider,
        quota_tracker=tracker,
    )

    status = manager.start_run(request_text="Data Analyst, Bangalore.")
    state = manager.get_state(status.thread_id)
    assert http_calls == 1
    assert tracker.requests_used == 1
    assert tracker.duplicate_queries_blocked == 1
    assert any(
        entry.get("status") == "duplicate_query_blocked"
        for entry in state.tool_execution_metadata
    )


def test_tool_argument_validation_against_plan() -> None:
    settings = _make_settings()
    plan = SearchPlan(
        canonical_role="Data Analyst",
        relevant_title_variants=["Data Analyst", "BI Analyst"],
        location="Bangalore",
        country="in",
        currency="INR",
        date_range_days=30,
    )

    with pytest.raises(ToolArgumentValidationError, match="country"):
        validate_tool_args_against_plan(
            {"job_title": "Data Analyst", "country": "us", "location": "Bangalore"},
            plan,
            search_retry_count=0,
            settings=settings,
        )

    with pytest.raises(ToolArgumentValidationError, match="location"):
        validate_tool_args_against_plan(
            {"job_title": "Data Analyst", "country": "in", "location": "Mumbai"},
            plan,
            search_retry_count=0,
            settings=settings,
        )

    with pytest.raises(ToolArgumentValidationError, match="align"):
        validate_tool_args_against_plan(
            {"job_title": "Registered Nurse", "country": "in", "location": "Bangalore"},
            plan,
            search_retry_count=0,
            settings=settings,
        )

    bounded = validate_tool_args_against_plan(
        {
            "job_title": "Data Analyst",
            "country": "in",
            "location": "Bangalore",
            "page": 5,
            "results_per_page": 50,
            "max_days_old": 90,
        },
        plan,
        search_retry_count=0,
        settings=settings,
    )
    assert bounded.page == 2
    assert bounded.max_days_old == 30


def test_conservative_deduplication_preserves_distinct_vacancies() -> None:
    p1 = JobPosting(
        provider_job_id="101",
        title="Software Engineer",
        employer="Acme Corp",
        location="Austin, TX",
        country="us",
        description="Team A backend microservices vacancy.",
        original_url="https://example.com/jobs/101?utm_source=adzuna",
    )
    # Same ID -> duplicate
    p1_dup_id = p1.model_copy(update={"original_url": "https://example.com/other"})
    # Same canonical URL (differs only by utm param) -> duplicate
    p1_dup_url = p1.model_copy(
        update={
            "provider_job_id": "102",
            "original_url": "https://example.com/jobs/101?utm_medium=cpc#top",
        }
    )
    # Distinct vacancy at SAME employer with SAME title, different ID, URL, and description -> MUST BE KEPT
    p2_distinct = JobPosting(
        provider_job_id="103",
        title="Software Engineer",
        employer="Acme Corp",
        location="Austin, TX",
        country="us",
        description="Team B data platform infrastructure vacancy.",
        original_url="https://example.com/jobs/103",
    )

    outcome = deduplicate_postings([p1, p1_dup_id, p1_dup_url, p2_distinct])
    assert outcome.fetched_count == 4
    assert outcome.duplicate_count == 2
    assert outcome.unique_count == 2
    assert [p.provider_job_id for p in outcome.unique_postings] == ["101", "103"]


def test_relevance_filtering_attributes_and_bounded_llm() -> None:
    plan = SearchPlan(
        canonical_role="Data Analyst",
        relevant_title_variants=["Data Analyst", "Business Data Analyst"],
        location="Bangalore",
        country="in",
        seniority="Senior",
        work_mode="remote",
        currency="INR",
    )

    postings = [
        # Missing optional seniority/work_mode/location -> "unknown", NOT rejected
        JobPosting(
            provider_job_id="keep-unknown-attrs",
            title="Data Analyst",
            location=None,
            country="in",
            description="SQL and Tableau reporting.",
        ),
        # Explicit conflicting seniority -> rejected
        JobPosting(
            provider_job_id="reject-intern",
            title="Data Analyst Intern",
            location="Bengaluru",
            country="in",
            description="Internship role.",
        ),
        # Explicit conflicting location -> rejected
        JobPosting(
            provider_job_id="reject-city",
            title="Senior Remote Data Analyst",
            location="Mumbai",
            country="in",
            description="Remote role.",
        ),
        # Unrelated role -> rejected
        JobPosting(
            provider_job_id="reject-role",
            title="Account Executive",
            location="Bangalore",
            country="in",
            description="B2B outbound sales.",
        ),
        # Borderline role -> classified by bounded LLM
        JobPosting(
            provider_job_id="borderline-1",
            title="Analytics Specialist",
            location="Bengaluru",
            country="in",
            description="Remote senior analytics insights.",
        ),
    ]

    # Note: reject-city has work_mode="remote" in title so location check treats remote as compatible,
    # let's ensure location test uses non-remote title for city mismatch:
    postings[2] = JobPosting(
        provider_job_id="reject-city",
        title="Senior Data Analyst",
        location="Mumbai",
        country="in",
        description="Onsite role in Mumbai.",
    )

    outcome = filter_relevant_postings(postings, plan, llm_factory=_Phase3TestLLM)
    kept_ids = [p.provider_job_id for p in outcome.relevant_postings]
    assert "keep-unknown-attrs" in kept_ids
    assert "borderline-1" in kept_ids
    assert outcome.llm_classified_count == 1

    unknown_kept = [p for p in outcome.relevant_postings if p.provider_job_id == "keep-unknown-attrs"][0]
    assert unknown_kept.relevance_attributes["seniority"] == "unknown"
    assert unknown_kept.relevance_attributes["work_mode"] == "unknown"
    assert unknown_kept.relevance_attributes["location"] == "unknown"

    rejected_ids = {p.provider_job_id for p in outcome.rejected_postings}
    assert rejected_ids == {"reject-intern", "reject-city", "reject-role"}


def test_search_broadening_max_two_retries_and_cumulative_results() -> None:
    # Each call returns 3 relevant postings -> 3 + 3 + 3 = 9 (< threshold 10) across initial + 2 retries
    call_queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        what = request.url.params.get("what", "")
        call_queries.append(what)
        prefix = f"q{len(call_queries)}"
        return httpx.Response(
            200,
            json={
                "count": 3,
                "results": [
                    _adzuna_item(f"{prefix}-{i}", "Data Analyst")
                    for i in range(3)
                ],
            },
        )

    tracker = QuotaTracker(budget_limit=25)
    settings = _make_settings(minimum_postings=10, max_search_retries=2)
    provider = AdzunaClient(
        settings=settings,
        sync_transport=httpx.MockTransport(handler),
        quota_tracker=tracker,
    )
    manager = ScoutRunManager(
        settings=settings,
        llm_factory=_Phase3TestLLM,
        jobs_provider=provider,
        quota_tracker=tracker,
    )

    status = manager.start_run(request_text="Data Analyst, Bangalore.")
    assert status.execution_status == "completed"
    state = manager.get_state(status.thread_id)

    assert state.search_retry_count == 2
    assert state.tool_calls_used == 3
    assert len(call_queries) == 3
    assert state.raw_posting_count == 9
    assert state.relevant_posting_count == 9
    assert state.search_plan is not None
    assert state.search_plan.country == "in"
    assert state.search_plan.location == "Bangalore"
    assert any("Threshold unmet" in w for w in state.warnings)


def test_zero_results_handling_completes_without_fabricating_postings() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"count": 0, "results": []})

    tracker = QuotaTracker(budget_limit=25)
    settings = _make_settings(minimum_postings=10, max_search_retries=2)
    provider = AdzunaClient(
        settings=settings,
        sync_transport=httpx.MockTransport(handler),
        quota_tracker=tracker,
    )
    manager = ScoutRunManager(
        settings=settings,
        llm_factory=_Phase3TestLLM,
        jobs_provider=provider,
        quota_tracker=tracker,
    )

    status = manager.start_run(request_text="Data Analyst, Bangalore.")
    state = manager.get_state(status.thread_id)
    assert status.execution_status == "completed"
    assert state.search_retry_count == 2
    assert state.raw_posting_count == 0
    assert state.relevant_posting_count == 0


def test_provider_error_handling_auth_rate_limit_timeout_and_budget() -> None:
    settings = _make_settings(max_api_retries=1)

    # 1. HTTP 401 must NOT retry
    auth_calls = 0

    def auth_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal auth_calls
        auth_calls += 1
        return httpx.Response(401, text="Invalid credentials")

    auth_client = AdzunaClient(
        settings=settings,
        sync_transport=httpx.MockTransport(auth_handler),
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(ProviderAuthError):
        auth_client.search_postings_sync(job_title="Data Analyst", country="in")
    assert auth_calls == 1

    # 2. HTTP 429 respects Retry-After header and retries
    slept: list[float] = []
    rl_calls = 0

    def rl_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal rl_calls
        rl_calls += 1
        if rl_calls == 1:
            return httpx.Response(429, headers={"Retry-After": "1.5"}, text="Rate limited")
        return httpx.Response(200, json={"count": 1, "results": [_adzuna_item("ok-1", "Data Analyst")]})

    rl_tracker = QuotaTracker(budget_limit=25)
    rl_client = AdzunaClient(
        settings=settings,
        sync_transport=httpx.MockTransport(rl_handler),
        quota_tracker=rl_tracker,
        sleep_fn=lambda s: slept.append(s),
    )
    rl_res = rl_client.search_postings_sync(job_title="Data Analyst", country="in")
    assert len(rl_res.postings) == 1
    assert slept == [1.5]
    assert rl_tracker.rate_limit_hits == 1

    # 3. Persistent 429 raises ProviderRateLimitError after max_api_retries
    def always_429(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "2"}, text="Still limited")

    always_429_client = AdzunaClient(
        settings=settings,
        sync_transport=httpx.MockTransport(always_429),
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(ProviderRateLimitError):
        always_429_client.search_postings_sync(job_title="Data Analyst", country="in")

    # 4. Timeout retries up to max_api_retries and raises ProviderTimeoutError
    timeout_calls = 0

    def timeout_handler(req: httpx.Request) -> httpx.Response:
        nonlocal timeout_calls
        timeout_calls += 1
        raise httpx.ReadTimeout("Timed out", request=req)

    timeout_client = AdzunaClient(
        settings=settings,
        sync_transport=httpx.MockTransport(timeout_handler),
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(ProviderTimeoutError):
        timeout_client.search_postings_sync(job_title="Data Analyst", country="in")
    assert timeout_calls == 2  # 1 initial + 1 retry

    # 5. Malformed JSON raises non-retryable AdzunaAPIError
    malformed_client = AdzunaClient(
        settings=settings,
        sync_transport=httpx.MockTransport(lambda _r: httpx.Response(200, text="{bad json")),
        sleep_fn=lambda _s: None,
    )
    with pytest.raises(AdzunaAPIError):
        malformed_client.search_postings_sync(job_title="Data Analyst", country="in")

    # 6. Live budget guard stops requests before network
    capped_tracker = QuotaTracker(budget_limit=1)
    capped_client = AdzunaClient(
        settings=settings,
        sync_transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"count": 0, "results": []})
        ),
        quota_tracker=capped_tracker,
    )
    capped_client.search_postings_sync(job_title="Data Analyst", country="in")
    with pytest.raises(QuotaExceededError):
        capped_client.search_postings_sync(job_title="Data Analyst", country="in")
