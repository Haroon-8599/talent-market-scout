# Talent Market Scout — Phase 2 LangGraph Architecture

## Overview

Phase 2 implements the stateful, human-in-the-loop (HITL) LangGraph `StateGraph` covering hiring request intake, ambiguity validation, bounded `interrupt()` / `Command(resume=...)` clarification, `InMemorySaver` checkpointing, structured `SearchPlan` generation, optional second `interrupt()` plan review, and FastAPI thread-scoped run endpoints.

Downstream retrieval, batch LLM extraction, NumPy metric aggregation, and market brief synthesis nodes (Phases 3–6) are explicitly wired into the compiled `StateGraph` topology as deferred pass-through nodes that preserve empty retrieval/brief fields (`raw_postings=[]`, `relevant_postings=[]`, `final_market_brief=None`) and record an explicit phase-boundary warning rather than simulating unbuilt features.

## Compiled Graph Visualization

Generated directly via `compiled_graph.get_graph().draw_mermaid()` (also saved in `docs/langgraph-architecture.mmd`):

```mermaid
flowchart TD
    __start__([__start__]) --> intake_hiring_request
    intake_hiring_request --> validate_request
    validate_request -->|clarify| human_clarification
    validate_request -->|plan| generate_search_plan
    validate_request -->|end_terminal| __end__([__end__])
    human_clarification -->|merge| merge_user_answers
    human_clarification -->|end_terminal| __end__
    merge_user_answers --> validate_request
    generate_search_plan -->|review| review_search_plan
    generate_search_plan -->|validate_plan| validate_search_plan
    generate_search_plan -->|end_terminal| __end__
    review_search_plan --> validate_search_plan
    validate_search_plan -->|search| search_agent
    validate_search_plan -->|end_terminal| __end__
    search_agent -->|tools| execute_jobs_api_tool
    search_agent -->|normalize| normalize_and_deduplicate
    execute_jobs_api_tool --> search_agent
    normalize_and_deduplicate --> filter_relevant_postings
    filter_relevant_postings -->|broaden| broaden_search
    filter_relevant_postings -->|batch| prepare_analysis_batches
    broaden_search --> search_agent
    prepare_analysis_batches --> analyze_postings
    analyze_postings --> merge_and_calculate_metrics
    merge_and_calculate_metrics --> generate_structured_market_brief
    generate_structured_market_brief --> validate_and_export
    validate_and_export --> __end__
```

## Conditional Edges & HITL Semantics

1. `route_after_validation`:
   - Routes clear requests (e.g., `"Data Analyst, Bangalore."`) directly to `generate_search_plan`.
   - Routes ambiguous requests (e.g., `"Engineer, Texas."`) to `human_clarification`.
   - Enforces bounded clarification (`max_clarification_attempts`, default `2`): if vague answers persist up to the cap while a supported market (`us` or `in`) and role exist, proceeds to `generate_search_plan` with documented warnings/assumptions; otherwise terminates cleanly as `failed`.
2. `human_clarification` & `review_search_plan`:
   - Perform **zero state mutations before `interrupt()`** so LangGraph node replay during `Command(resume=...)` is strictly idempotent.
   - `merge_user_answers` updates `clarification_attempts`, `clarification_history`, and merged hiring fields after resumption, then loops back to `validate_request`.
3. `route_plan_approval`:
   - Disabled by default (`plan_approval_enabled=False`) so runs flow straight to `validate_search_plan`.
   - When enabled, pauses at `review_search_plan` to allow plan approval, field edits, or cancellation.

## FastAPI Run APIs

- `POST /api/runs` — Start a new run under a server-generated `thread_id`.
- `GET /api/runs/{thread_id}` — Retrieve current status and pending interrupt payload.
- `POST /api/runs/{thread_id}/resume` — Resume the paused graph on the same `thread_id` using `Command(resume=...)`.
- `POST /api/runs/{thread_id}/cancel` — Gracefully cancel an active/paused run.
- `GET /api/runs/{thread_id}/plan` — Retrieve the validated `SearchPlan`.
- `GET /api/runs/{thread_id}/state` — Retrieve sanitized execution state without secrets or raw LLM reasoning.
