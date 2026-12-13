"""Compiled LangGraph StateGraph builder and Mermaid visualization exporter."""

from collections.abc import Callable
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, START, StateGraph

from app.agent.nodes import (
    build_workflow_nodes,
    route_after_clarification,
    route_after_plan_validation,
    route_after_validation,
    route_plan_approval,
    route_posting_sufficiency,
    route_search_agent_tools,
)
from app.agent.state import MarketScoutState
from app.core.config import Settings, get_settings
from app.core.llm import create_llm
from app.services.adzuna_client import AdzunaClient
from app.services.jobs_provider import JobsProvider, QuotaTracker


def build_scout_graph(
    *,
    settings: Settings | None = None,
    checkpointer: InMemorySaver | None = None,
    llm_factory: Callable[[], Any] | None = None,
    jobs_provider: JobsProvider | None = None,
    quota_tracker: QuotaTracker | None = None,
) -> tuple[Any, InMemorySaver]:
    """Build and compile the explicit Talent Market Scout StateGraph."""
    resolved_settings = settings or get_settings()
    resolved_quota_tracker = quota_tracker or QuotaTracker(
        budget_limit=resolved_settings.live_request_budget
    )
    resolved_provider = jobs_provider or AdzunaClient(
        settings=resolved_settings,
        quota_tracker=resolved_quota_tracker,
    )
    if checkpointer is None:
        serde = JsonPlusSerializer(
            allowed_msgpack_modules=[
                ("app.schemas.agent", "ClarificationQuestion"),
                ("app.schemas.agent", "ClarificationTurn"),
                ("app.schemas.agent", "SearchPlan"),
            ]
        )
        resolved_checkpointer = InMemorySaver(serde=serde)
    else:
        resolved_checkpointer = checkpointer
    resolved_llm_factory = llm_factory or (lambda: create_llm(resolved_settings))

    nodes = build_workflow_nodes(
        settings=resolved_settings,
        llm_factory=resolved_llm_factory,
        jobs_provider=resolved_provider,
        quota_tracker=resolved_quota_tracker,
    )

    builder = StateGraph(MarketScoutState)
    for name, fn in nodes.items():
        builder.add_node(name, fn)

    # Entry -> Intake -> Validate
    builder.add_edge(START, "intake_hiring_request")
    builder.add_edge("intake_hiring_request", "validate_request")

    # Conditional Clarification Loop
    builder.add_conditional_edges(
        "validate_request",
        route_after_validation,
        {
            "clarify": "human_clarification",
            "plan": "generate_search_plan",
            "end_terminal": END,
        },
    )
    builder.add_conditional_edges(
        "human_clarification",
        route_after_clarification,
        {
            "merge": "merge_user_answers",
            "end_terminal": END,
        },
    )
    builder.add_edge("merge_user_answers", "validate_request")

    # Search Planning & Optional Second Interrupt
    builder.add_conditional_edges(
        "generate_search_plan",
        route_plan_approval,
        {
            "review": "review_search_plan",
            "validate_plan": "validate_search_plan",
            "end_terminal": END,
        },
    )
    builder.add_edge("review_search_plan", "validate_search_plan")
    builder.add_conditional_edges(
        "validate_search_plan",
        route_after_plan_validation,
        {
            "search": "search_agent",
            "end_terminal": END,
        },
    )

    # Downstream Phase 3-6 Workflow Topology
    builder.add_conditional_edges(
        "search_agent",
        lambda state: route_search_agent_tools(
            state,
            per_run_tool_call_limit=resolved_settings.per_run_tool_call_limit,
        ),
        {
            "tools": "execute_jobs_api_tool",
            "normalize": "normalize_and_deduplicate",
        },
    )
    builder.add_edge("execute_jobs_api_tool", "search_agent")
    builder.add_edge("normalize_and_deduplicate", "filter_relevant_postings")
    builder.add_conditional_edges(
        "filter_relevant_postings",
        lambda state: route_posting_sufficiency(
            state,
            per_run_tool_call_limit=resolved_settings.per_run_tool_call_limit,
            quota_tracker=resolved_quota_tracker,
        ),
        {
            "broaden": "broaden_search",
            "batch": "prepare_analysis_batches",
        },
    )
    builder.add_edge("broaden_search", "search_agent")
    builder.add_edge("prepare_analysis_batches", "analyze_postings")
    builder.add_edge("analyze_postings", "merge_and_calculate_metrics")
    builder.add_edge("merge_and_calculate_metrics", "generate_structured_market_brief")
    builder.add_edge("generate_structured_market_brief", "validate_and_export")
    builder.add_edge("validate_and_export", END)

    compiled = builder.compile(checkpointer=resolved_checkpointer)
    return compiled, resolved_checkpointer


def export_graph_mermaid(compiled_graph: Any) -> str:
    """Render a Mermaid flowchart directly from the compiled LangGraph topology."""
    return compiled_graph.get_graph().draw_mermaid()
