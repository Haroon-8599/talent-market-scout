"""FastAPI endpoints for starting, inspecting, resuming, and cancelling agent runs."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.schemas.agent import (
    GraphTopologyResponse,
    ResumeRunRequest,
    RunStatusResponse,
    SanitizedRunStateResponse,
    SearchPlanResponse,
    StartRunRequest,
)
from app.schemas.brief import (
    ComputedMetricsResponse,
    EvidenceRegistryResponse,
    MarketBriefResponse,
)
from app.services.run_manager import (
    InvalidRunStateError,
    RunNotFoundError,
    ScoutRunManager,
)

router = APIRouter(prefix="/runs", tags=["runs"])


def _get_run_manager(request: Request) -> ScoutRunManager:
    manager = getattr(request.app.state, "run_manager", None)
    if not isinstance(manager, ScoutRunManager):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Run manager is not initialized.",
        )
    return manager


@router.get(
    "",
    response_model=list[RunStatusResponse],
    summary="List session research runs",
)
def list_runs(
    manager: ScoutRunManager = Depends(_get_run_manager),
) -> list[RunStatusResponse]:
    """Return runs created in the active server session (in-memory)."""
    return manager.list_runs()


@router.get(
    "/graph/topology",
    response_model=GraphTopologyResponse,
    summary="Retrieve compiled LangGraph topology",
)
def get_graph_topology(
    manager: ScoutRunManager = Depends(_get_run_manager),
) -> GraphTopologyResponse:
    """Return compiled LangGraph nodes, conditional edges, and Mermaid representation."""
    return manager.get_graph_topology()


@router.post(
    "",
    response_model=RunStatusResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Start a new Talent Market Scout run",
)
def start_run(
    payload: StartRunRequest,
    manager: ScoutRunManager = Depends(_get_run_manager),
) -> RunStatusResponse:
    """Start a new graph execution and return initial status or clarification interrupt."""
    return manager.start_run(
        request_text=payload.request,
        plan_approval_enabled=payload.plan_approval_enabled,
        run_overrides={
            "role_override": payload.role_override,
            "location_override": payload.location_override,
            "seniority_override": payload.seniority_override,
            "work_mode_override": payload.work_mode_override,
            "currency_override": payload.currency_override,
            "target_postings": payload.target_postings,
            "minimum_postings": payload.minimum_postings,
            "search_date_range_days": payload.search_date_range_days,
        },
        background=payload.background,
    )


@router.get(
    "/{thread_id}",
    response_model=RunStatusResponse,
    summary="Retrieve current run status",
)
def get_run_status(
    thread_id: str,
    manager: ScoutRunManager = Depends(_get_run_manager),
) -> RunStatusResponse:
    """Return current execution status and any active interrupt payload."""
    try:
        return manager.get_status(thread_id)
    except RunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/{thread_id}/resume",
    response_model=RunStatusResponse,
    summary="Resume an interrupted run",
)
def resume_run(
    thread_id: str,
    payload: ResumeRunRequest,
    manager: ScoutRunManager = Depends(_get_run_manager),
) -> RunStatusResponse:
    """Resume a paused run on the same thread with user clarification or plan decision."""
    try:
        return manager.resume_run(thread_id, payload)
    except RunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidRunStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post(
    "/{thread_id}/cancel",
    response_model=RunStatusResponse,
    summary="Cancel an active or paused run",
)
def cancel_run(
    thread_id: str,
    manager: ScoutRunManager = Depends(_get_run_manager),
) -> RunStatusResponse:
    """Cancel an active or interrupted run gracefully."""
    try:
        return manager.cancel_run(thread_id)
    except RunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidRunStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get(
    "/{thread_id}/plan",
    response_model=SearchPlanResponse,
    summary="Retrieve generated search plan",
)
def get_run_plan(
    thread_id: str,
    manager: ScoutRunManager = Depends(_get_run_manager),
) -> SearchPlanResponse:
    """Return the validated SearchPlan for a run once generated."""
    try:
        return manager.get_plan(thread_id)
    except RunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidRunStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get(
    "/{thread_id}/state",
    response_model=SanitizedRunStateResponse,
    summary="Retrieve sanitized execution state",
)
def get_run_state(
    thread_id: str,
    manager: ScoutRunManager = Depends(_get_run_manager),
) -> SanitizedRunStateResponse:
    """Return sanitized LangGraph state fields for inspection without secrets."""
    try:
        return manager.get_state(thread_id)
    except RunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get(
    "/{thread_id}/metrics",
    response_model=ComputedMetricsResponse,
    summary="Retrieve computed market metrics",
)
def get_run_metrics(
    thread_id: str,
    manager: ScoutRunManager = Depends(_get_run_manager),
) -> ComputedMetricsResponse:
    """Return deterministic NumPy demand, compensation, skill, and outlook metrics."""
    try:
        return manager.get_metrics(thread_id)
    except RunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidRunStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get(
    "/{thread_id}/brief",
    response_model=MarketBriefResponse,
    summary="Retrieve validated structured market brief",
)
def get_run_brief(
    thread_id: str,
    manager: ScoutRunManager = Depends(_get_run_manager),
) -> MarketBriefResponse:
    """Return the validated Pydantic MarketBrief and rendered Markdown."""
    try:
        return manager.get_brief(thread_id)
    except RunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidRunStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get(
    "/{thread_id}/evidence",
    response_model=EvidenceRegistryResponse,
    summary="Retrieve posting evidence records",
)
def get_run_evidence(
    thread_id: str,
    manager: ScoutRunManager = Depends(_get_run_manager),
) -> EvidenceRegistryResponse:
    """Return verified posting evidence records backing the run's brief."""
    try:
        return manager.get_evidence(thread_id)
    except RunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get(
    "/{thread_id}/export",
    summary="Download market brief as JSON or Markdown",
)
def export_run_brief(
    thread_id: str,
    format: Literal["json", "markdown", "md"] = Query(default="json"),
    manager: ScoutRunManager = Depends(_get_run_manager),
) -> Response:
    """Export the validated MarketBrief as downloadable JSON or Markdown."""
    try:
        filename, media_type, content = manager.export_brief(thread_id, format)
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except RunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidRunStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
