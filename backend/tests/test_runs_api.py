"""FastAPI integration tests for Phase 2 LangGraph run endpoints."""

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from tests.test_langgraph_workflow import _ControlledLLM


def _make_client() -> TestClient:
    settings = Settings(
        _env_file=None,
        google_api_key="AIzaFakeTestKey123456789012345",
        adzuna_app_id="test_id_1234",
        adzuna_app_key="test_key_5678",
    )
    app = create_app(settings=settings, llm_factory=_ControlledLLM)
    return TestClient(app)


def test_api_run_start_status_resume_plan_and_state() -> None:
    client = _make_client()

    start_resp = client.post("/api/runs", json={"request": "Engineer, Texas."})
    assert start_resp.status_code == 201
    start_data = start_resp.json()
    thread_id = start_data["thread_id"]
    assert thread_id.startswith("scout-")
    assert start_data["execution_status"] == "awaiting_clarification"
    assert start_data["pending_interrupt"]["interrupt_type"] == "clarification"

    # Plan is not ready yet
    early_plan = client.get(f"/api/runs/{thread_id}/plan")
    assert early_plan.status_code == 409

    # Poll status
    status_resp = client.get(f"/api/runs/{thread_id}")
    assert status_resp.status_code == 200
    assert status_resp.json()["execution_status"] == "awaiting_clarification"

    # Resume on same thread
    resume_resp = client.post(
        f"/api/runs/{thread_id}/resume",
        json={"answers": {"role_specialization": "Senior Backend Python Engineer"}},
    )
    assert resume_resp.status_code == 200
    resumed_data = resume_resp.json()
    assert resumed_data["thread_id"] == thread_id
    assert resumed_data["execution_status"] == "completed"
    assert resumed_data["has_search_plan"] is True

    # Retrieve plan & sanitized state
    plan_resp = client.get(f"/api/runs/{thread_id}/plan")
    assert plan_resp.status_code == 200
    plan_data = plan_resp.json()
    assert plan_data["search_plan"]["country"] == "us"
    assert plan_data["search_plan"]["currency"] == "USD"

    state_resp = client.get(f"/api/runs/{thread_id}/state")
    assert state_resp.status_code == 200
    state_data = state_resp.json()
    assert state_data["parsed_role"] == "Backend Python Engineer"
    assert state_data["seniority"] == "senior"
    assert "AIzaFakeTestKey" not in state_resp.text
    assert "test_key_5678" not in state_resp.text


def test_api_unknown_thread_and_cancel_flow() -> None:
    client = _make_client()

    assert client.get("/api/runs/does-not-exist").status_code == 404
    assert client.get("/api/runs/does-not-exist/state").status_code == 404
    assert client.post("/api/runs/does-not-exist/cancel").status_code == 404

    paused = client.post("/api/runs", json={"request": "Engineer, Texas."}).json()
    tid = paused["thread_id"]

    cancel_resp = client.post(f"/api/runs/{tid}/cancel")
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["execution_status"] == "cancelled"

    # Resuming after cancellation returns 409
    after_cancel = client.post(
        f"/api/runs/{tid}/resume",
        json={"answer_text": "Backend Engineer"},
    )
    assert after_cancel.status_code == 409


def test_api_graph_topology_list_runs_and_background_execution() -> None:
    import time

    client = _make_client()

    topo_resp = client.get("/api/runs/graph/topology")
    assert topo_resp.status_code == 200
    topo = topo_resp.json()
    node_ids = {n["id"] for n in topo["nodes"]}
    assert "intake_hiring_request" in node_ids
    assert "human_clarification" in node_ids
    assert "search_agent" in node_ids
    assert any(e["conditional"] for e in topo["edges"])

    # Background execution with structured overrides
    bg_resp = client.post(
        "/api/runs",
        json={
            "request": "Data Analyst, Bangalore.",
            "target_postings": 40,
            "minimum_postings": 15,
            "search_date_range_days": 14,
            "background": True,
        },
    )
    assert bg_resp.status_code == 201
    tid = bg_resp.json()["thread_id"]

    final_status = bg_resp.json()
    for _ in range(30):
        poll = client.get(f"/api/runs/{tid}")
        assert poll.status_code == 200
        final_status = poll.json()
        if final_status["execution_status"] != "running":
            break
        time.sleep(0.05)

    assert final_status["execution_status"] == "completed"
    assert "intake_hiring_request" in final_status["executed_nodes"]
    assert "validate_and_export" in final_status["executed_nodes"]

    list_resp = client.get("/api/runs")
    assert list_resp.status_code == 200
    assert any(r["thread_id"] == tid for r in list_resp.json())

    # Background HITL resume must immediately report 'running' so frontend polls cleanly
    paused_bg = client.post(
        "/api/runs",
        json={"request": "Engineer, Texas.", "background": True},
    ).json()
    ptid = paused_bg["thread_id"]
    for _ in range(30):
        st = client.get(f"/api/runs/{ptid}").json()
        if st["execution_status"] != "running":
            break
        time.sleep(0.05)
    assert st["execution_status"] == "awaiting_clarification"

    resumed_bg = client.post(
        f"/api/runs/{ptid}/resume",
        json={"answers": {"role_specialization": "Senior Backend Python Engineer"}, "background": True},
    )
    assert resumed_bg.status_code == 200
    assert resumed_bg.json()["execution_status"] in {"running", "completed"}

    for _ in range(30):
        st2 = client.get(f"/api/runs/{ptid}").json()
        if st2["execution_status"] != "running":
            break
        time.sleep(0.05)
    assert st2["execution_status"] == "completed"
