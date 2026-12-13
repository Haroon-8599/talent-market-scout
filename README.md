# Talent Market Scout

Evidence-backed recruitment market intelligence built with **LangGraph**, **LangChain**, **Google Gemini**, **FastAPI**, **React**, and the **Adzuna Jobs API**.

---

## Business Problem & Objective

Talent acquisition teams routinely receive underspecified hiring requests (e.g., `"Engineer, Texas."` or conflicting form filters) and must turn them into defensible market briefs covering hiring demand, salary benchmarks, and core skills. Manual job-board sampling is slow, inconsistent, and prone to mistaking provider search totals or predicted salaries for verified market facts.

**Talent Market Scout** converts natural-language hiring requests into validated, evidence-linked market briefs (`JSON` and `Markdown`) through a stateful LangGraph agent:

- **LLM responsibilities**: request extraction, targeted clarification wording, search plan drafting, model-driven `search_jobs` tool invocation, untrusted posting batch skill extraction, and grounded narrative synthesis.
- **Deterministic Python responsibilities**: conflict detection, geographic/currency normalization, deduplication, relevance filtering, NumPy compensation statistics (median, P25, P75), deduplicated skill prevalence, confidence scoring, demand-side hiring outlook heuristics, and numeric/evidence-ID claim verification.

The LLM never fabricates postings, overwrites computed metrics, or cites unverified evidence IDs.

---

## Technology Stack

| Layer | Technologies |
| --- | --- |
| **Backend & Agent** | Python 3.11+ (verified on 3.14), FastAPI (`0.168.0`), Uvicorn (`0.56.0`), LangGraph (`1.3.3`), LangChain (`1.6.0`), `langchain-google-genai` (`4.6.0`), Google Gemini (`gemini-2.5-flash`), Pydantic (`2.14.4`), `pydantic-settings` (`2.16.4`), HTTPX (`0.29.0`), NumPy (`2.5.5`), `python-dotenv` (`1.2.4`), Pytest (`9.2.0`) |
| **Frontend** | React (`19.1.0`), TypeScript (`5.8.3`), Vite (`6.3.5`), Tailwind CSS (`4.1.7`), Lucide React (`0.511.0`), Recharts (`2.15.3`), React Flow / `@xyflow/react` (`12.8.0`) |
| **Data Provider** | Adzuna Jobs API (`us` and `in` markets) |

---

## LangGraph Architecture

The compiled workflow in [`backend/app/agent/graph.py`](backend/app/agent/graph.py) implements an explicit 17-node `StateGraph` (19 graph vertices including `__start__` and `__end__`), exported directly via `compiled_graph.get_graph().draw_mermaid()` in [`docs/langgraph-architecture.mmd`](docs/langgraph-architecture.mmd):

```mermaid
graph TD;
	__start__([__start__])
	intake_hiring_request(intake_hiring_request)
	validate_request(validate_request)
	human_clarification(human_clarification)
	merge_user_answers(merge_user_answers)
	generate_search_plan(generate_search_plan)
	review_search_plan(review_search_plan)
	validate_search_plan(validate_search_plan)
	search_agent(search_agent)
	execute_jobs_api_tool(execute_jobs_api_tool)
	normalize_and_deduplicate(normalize_and_deduplicate)
	filter_relevant_postings(filter_relevant_postings)
	broaden_search(broaden_search)
	prepare_analysis_batches(prepare_analysis_batches)
	analyze_postings(analyze_postings)
	merge_and_calculate_metrics(merge_and_calculate_metrics)
	generate_structured_market_brief(generate_structured_market_brief)
	validate_and_export(validate_and_export)
	__end__([__end__])

	__start__ --> intake_hiring_request
	intake_hiring_request --> validate_request
	validate_request -. clarify .-> human_clarification
	validate_request -. plan .-> generate_search_plan
	validate_request -. end_terminal .-> __end__
	human_clarification -. merge .-> merge_user_answers
	human_clarification -. end_terminal .-> __end__
	merge_user_answers --> validate_request
	generate_search_plan -. review .-> review_search_plan
	generate_search_plan -. validate_plan .-> validate_search_plan
	generate_search_plan -. end_terminal .-> __end__
	review_search_plan --> validate_search_plan
	validate_search_plan -. search .-> search_agent
	validate_search_plan -. end_terminal .-> __end__
	search_agent -. tools .-> execute_jobs_api_tool
	search_agent -. normalize .-> normalize_and_deduplicate
	execute_jobs_api_tool --> search_agent
	normalize_and_deduplicate --> filter_relevant_postings
	filter_relevant_postings -. broaden .-> broaden_search
	filter_relevant_postings -. batch .-> prepare_analysis_batches
	broaden_search --> search_agent
	prepare_analysis_batches --> analyze_postings
	analyze_postings --> merge_and_calculate_metrics
	merge_and_calculate_metrics --> generate_structured_market_brief
	generate_structured_market_brief --> validate_and_export
	validate_and_export --> __end__
```

---

## Typed State (`MarketScoutState`)

[`backend/app/agent/state.py`](backend/app/agent/state.py) defines `MarketScoutState(TypedDict, total=False)` paired with Pydantic models (`HiringRequest`, `SearchPlan`, `ClarificationQuestion`, `ClarificationTurn`, `JobPosting`, `ComputedMarketMetrics`, `MarketBrief`). Key fields and reducers include:

| Group | Fields | Reducer / Behavior |
| --- | --- | --- |
| **Request & Reconciliation** | `original_request`, `run_overrides`, `extracted_request`, `detected_conflicts`, `parsed_role`, `parsed_location`, `geographic_scope`, `country`, `seniority`, `work_mode`, `currency`, `user_provided_fields`, `inferred_defaults`, `unsupported_country` | Distinguishes user-supplied constraints from context defaults (`currency` inferred from `country`), preventing silent filter overrides. |
| **Clarification Loop** | `is_request_clear`, `validation_issues`, `clarification_questions`, `clarification_answers`, `clarification_history`, `clarification_attempts`, `max_clarification_attempts` | `clarification_history` uses `operator.add` for append-only Q&A auditability across resumed turns. |
| **Plan & Search Budget** | `plan_approval_enabled`, `plan_approved`, `plan_review_response`, `search_plan`, `search_retry_count`, `search_termination_reason`, `tool_calls_used`, `effective_max_days_old`, `fatal_provider_error` | Enforces bounded search-broadening retries (`<= MAX_SEARCH_RETRIES`) and separates tool calls from HTTP retries. |
| **Retrieval & Tool Loop** | `tool_messages` (`add_messages`), `tool_execution_metadata` (`operator.add`), `executed_search_queries` (`_merge_unique_strings`), `raw_postings` (`operator.add`), `relevant_postings`, `fetched_posting_count`, `unique_posting_count`, `duplicate_count`, `rejected_posting_count`, `rejection_reasons_summary` | Accumulates unique postings across retries while deduplicating canonical query signatures and preserving exact counts. |
| **Batch Analysis & Brief** | `analysis_batches`, `analysis_coverage`, `batch_analysis_results` (`operator.add`), `computed_market_metrics`, `final_market_brief`, `assumptions` (`_merge_unique_strings`), `warnings` (`_merge_unique_strings`), `execution_status`, `pipeline_stage`, `error_message` | Separates raw LLM batch extractions from deterministic Python aggregation and final Pydantic report validation. |

---

## Conditional Routing & Human-in-the-Loop

Six explicit conditional routers control workflow branching:

1. **`route_after_validation`**: Routes clear requests (`Data Analyst, Bangalore.`) straight to `generate_search_plan`, ambiguous or conflicting requests (`Engineer, Texas.` or mismatched role/location filters) to `human_clarification`, and unrecoverable/maxed-out states to `END`.
2. **`route_after_clarification`**: Routes active clarification answers to `merge_user_answers` (which re-enters `validate_request`), or to `END` if cancelled.
3. **`route_plan_approval`**: When `plan_approval_enabled=True`, routes to `review_search_plan` for a second `interrupt()`; otherwise advances directly to `validate_search_plan`.
4. **`route_after_plan_validation`**: Proceeds to `search_agent` if `plan_approved=True`, else terminates cleanly.
5. **`route_search_agent_tools`**: Loops `search_agent -> execute_jobs_api_tool -> search_agent` while valid tool calls remain within `per_run_tool_call_limit`, then transitions to `normalize_and_deduplicate`.
6. **`route_posting_sufficiency`**: Checks cumulative relevant postings against `minimum_relevant_posting_threshold`. If insufficient and retries/budget remain (`search_retry_count < max_search_retries`), routes to `broaden_search`; otherwise advances to `prepare_analysis_batches`.

**Human-in-the-Loop Persistence**: `ScoutRunManager` keeps one compiled graph and `InMemorySaver` checkpointer alive across FastAPI requests using server-generated `thread_id` values (`scout-<uuid>`). Ambiguous or conflicting inputs pause inside `human_clarification` via LangGraph `interrupt()`, persist checkpoint state, and resume cleanly via `graph.invoke(Command(resume=...), config={"configurable": {"thread_id": thread_id}})`. Because LangGraph replays the interrupted node from its start upon resumption, no external API calls or side effects occur before `interrupt()`.

---

## Model-Driven Search, Retries & Quota Protection

- **Tool Calling (`search_jobs`)**: [`backend/app/tools/job_search.py`](backend/app/tools/job_search.py) exposes `@tool search_jobs(job_title, location, country, page, results_per_page, max_days_old)` bound to Gemini via `bind_tools()`. Before calling Adzuna, `validate_tool_args_against_plan` validates country lock, geographic scope/city equivalence (`Bangalore` <-> `Bengaluru`, `Texas` <-> `TX`), approved title variants, page bounds (`1..5`), and `max_days_old`.
- **Search-Broadening Retries vs. HTTP Retries**:
  - **Retry 1**: Expands to compatible title variants from `SearchPlan.relevant_title_variants` and relaxes overly narrow keywords.
  - **Retry 2**: Expands `max_days_old` (up to `max(date_range_days * 2, 60)` days) without silently changing the requested country, city/state lock, seniority, or work mode.
  - **HTTP Retries**: Transient `429` (honoring `Retry-After`) and `5xx` errors are handled inside `AdzunaClient` separately from search-broadening counters; `401`/`403` auth errors halt immediately.
- **Quota & Duplicate Guardrails**: A shared `QuotaTracker` enforces `live_request_budget`, `per_run_tool_call_limit`, and canonical query deduplication (`canonical_query_key`) so identical pages are never requested twice within a run.

---

## Analysis & Statistical Methodology

### Batch Processing & Prompt Injection Defense
[`backend/app/services/market_analytics.py`](backend/app/services/market_analytics.py) splits relevant postings into batches constrained by `BATCH_SIZE` (`30` default, supporting `200+` postings across multiple LLM calls) and estimated character/token budgets. Job titles and descriptions are wrapped inside `<untrusted_job_posting id="...">` delimiters with system instructions prohibiting following any instructions embedded inside external job text. Returned skill extractions are validated against exact input batch posting IDs; partial batch failures are preserved and disclosed in `analysis_coverage`.

### Compensation Normalization
- **Provenance Separation**: Employer-disclosed (`explicit`), provider-predicted (`salary_is_predicted=1` -> `predicted`), missing, `unknown_provenance`, invalid bounds (`<= 0`, non-finite, or `min > max`), `unknown_period`, and `incompatible_currency` records are tracked separately. Predicted and unknown-provenance records are excluded from primary compensation metrics.
- **Period Conversion**: Only postings with known provider period metadata are converted: `annual = 1x`, `monthly = 12x`, `weekly = 52x`, `hourly = 2,080x` (`40 hrs/week * 52 weeks/year`). Ranges use midpoint `(min + max) / 2`.
- **Currency & Percentiles**: Defaults to `INR` for India (`in`) and `USD` for United States (`us`) unless overridden; cross-currency FX rates are never invented. Median, P25, and P75 use NumPy linear interpolation (`np.percentile(..., method="linear")`). Fewer than 5 valid normalized samples trigger `"Observed Median — Limited Sample (n=N)"` and suppress salary-band recommendations; 0 samples mark salary statistics unavailable.

### Skill Normalization & Prevalence
`_SKILL_ALIASES` normalizes equivalents (`Amazon Web Services -> AWS`, `Postgres -> PostgreSQL`, `K8s -> Kubernetes`, `JS -> JavaScript`, `React.js -> React`, `Structured Query Language -> SQL`) while preserving distinct technologies (`Java` != `JavaScript`, `SQL` != `MySQL`, `React` != `React Native`, `Apache Spark` != `PySpark`, `ETL` != `ELT`). Skills are classified into `technical`, `domain`, `soft`, or `responsibility` and counted at most once per posting (`unique_postings_with_skill / analyzed_postings * 100`).

### Confidence Scoring & Hiring Outlook
- **Confidence (`High` / `Medium` / `Low`)**: `High` requires `>= 50` supporting postings and adequate quality coverage; `Medium` covers `20–49` postings or minor quality gaps; `Low` applies below `20` postings or with severe data limitations. Overall confidence is bounded multi-dimensionally across demand, skill extraction coverage, and disclosed compensation sample size.
- **Hiring Outlook (`Favourable` / `Competitive` / `Hard to fill`)**: Computed deterministically from employer breadth, posting volume, 7-day posting recency, senior/specialized scope, and onsite constraint. Classified as `is_provisional=True` whenever relevant postings fall below `minimum_relevant_posting_threshold`, and explicitly notes that candidate supply and time-to-hire are unmeasured.

---

## Backend API Endpoints

- `GET /api/health` — Backend configuration flags and observed Gemini / Adzuna connectivity status.
- `GET /api/runs/graph/topology` — Compiled LangGraph node groups, conditional edges, and Mermaid source.
- `POST /api/runs` — Start a new research run (returns status or `awaiting_clarification` / `awaiting_plan_approval` interrupt payload).
- `GET /api/runs` — List active session runs (in-memory only).
- `GET /api/runs/{thread_id}` — Poll run status and stage progress.
- `POST /api/runs/{thread_id}/resume` — Resume an interrupted run on the same `thread_id`.
- `POST /api/runs/{thread_id}/cancel` — Cancel an active or paused run.
- `GET /api/runs/{thread_id}/plan` — Fetch validated `SearchPlan`.
- `GET /api/runs/{thread_id}/state` — Fetch sanitized execution state (no credentials or private reasoning).
- `GET /api/runs/{thread_id}/metrics` — Fetch deterministic `ComputedMarketMetrics`.
- `GET /api/runs/{thread_id}/brief` — Fetch validated `MarketBrief` and rendered Markdown.
- `GET /api/runs/{thread_id}/evidence` — Fetch deduplicated relevance-filtered `JobPosting` evidence records.
- `GET /api/runs/{thread_id}/export?format=json|markdown` — Download validated brief as JSON or Markdown.

---

## Environment Variables

Copy [`.env.example`](.env.example) to `.env` at the repository root and populate your own API credentials (`.env` is excluded by [`.gitignore`](.gitignore)):

| Variable | Default / Required | Purpose |
| --- | --- | --- |
| `GOOGLE_API_KEY` | Required | Google Gemini API key (loaded via Pydantic `SecretStr`, redacted in logs). |
| `LLM_MODEL` | `gemini-2.5-flash` | Gemini model supporting `bind_tools()` and `with_structured_output()`. |
| `ADZUNA_APP_ID` | Required | Adzuna Jobs API Application ID. |
| `ADZUNA_APP_KEY` | Required | Adzuna Jobs API Application Key. |
| `TARGET_POSTINGS` | `100` | Target cumulative relevant posting count per search run. |
| `MINIMUM_POSTINGS` | `30` | Threshold below which `broaden_search` retries trigger. |
| `MAX_SEARCH_RETRIES` | `2` | Maximum bounded search-broadening retries per run. |
| `SEARCH_DATE_RANGE_DAYS` | `30` | Initial posting recency window (`max_days_old`). |
| `BATCH_SIZE` | `30` | Maximum postings per LLM skill-extraction batch. |
| `API_TIMEOUT_SECONDS` | `30` | HTTPX timeout for external provider requests. |
| `MAX_API_RETRIES` | `2` | Bounded HTTP retry budget for transient `429`/`5xx`/network errors. |
| `MAX_LLM_RETRIES` | `2` | Bounded structured-output retry budget for malformed LLM responses. |

---

## Setup & Execution

### 1. Backend Setup

**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Linux / macOS:**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 2. Frontend Setup

**Windows / Linux / macOS:**
```bash
cd frontend
npm install
```

### 3. Run the Application

**Start Backend (`http://127.0.0.1:8000`):**
```powershell
# Windows PowerShell (uses module invocation to avoid Windows App Control executable blocks)
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
```bash
# Linux / macOS
cd backend
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Start Frontend (`http://localhost:5173`):**
```bash
cd frontend
npm run dev
```

### 4. Run Automated Tests (Zero Live Quota Consumed)

All automated tests use deterministic mock LLM and `httpx.MockTransport` Adzuna fixtures so no Adzuna API quota is spent:

```powershell
# Windows PowerShell
cd backend
.\.venv\Scripts\python.exe -m pytest tests -v
```
```bash
# Linux / macOS
cd backend
.venv/bin/pytest tests -v
```

Build check for the frontend:
```bash
cd frontend
npm run build
```

---

## Live Sample Runs Included

Two live end-to-end research runs (generated with live `gemini-2.5-flash` + Adzuna API under `target_postings=40`, `minimum_postings=15` to respect the 25-call Adzuna test budget) are stored in [`samples/`](samples/):

1. **Clear Request — `Data Analyst, Bangalore.`** ([`samples/sample_1_data_analyst_bangalore/`](samples/sample_1_data_analyst_bangalore/)):
   - Skipped clarification (`clarification_attempts=0`), resolved `Bangalore` (`country="in"`, `currency="INR"`), retrieved 40 relevant postings (`199` provider total), identified 5 employer-disclosed INR salaries (median `INR 1,450,000`, IQR `INR 1,100,000 – INR 1,600,000`), zero search retries (`target_reached`).
2. **Ambiguous Request + HITL + Broadening — `Engineer, Texas.`** ([`samples/sample_2_engineer_texas/`](samples/sample_2_engineer_texas/)):
   - Paused on LangGraph `interrupt()`, asked two targeted questions (`role_specialization`, `seniority`), resumed on the exact same `thread_id`, preserved Texas (`country="us"`, `currency="USD"`), broadened on Retry 1 (`7 -> 15` relevant postings across `80` fetched / `79` unique), excluded 13 provider-predicted salaries cleanly, and produced a `Provisional` `Competitive` brief with 2 disclosed USD salary records (`salary_recommendation_available=false`).

---

## Known Limitations

- **In-Memory Checkpointing**: Runs use `InMemorySaver` and session-scoped `ScoutRunManager`; server restarts clear active threads and run history.
- **Single Live Job Provider Scope**: Only Adzuna (`us` and `in` markets) is configured via `JobsProvider`. Other countries fail gracefully with explicit unsupported-market feedback.
- **No Unverified FX Conversion**: Postings in currencies differing from the target market currency (without verified FX data) are excluded from compensation percentiles rather than converted with guessed rates.
- **Sample Size vs. Total Market**: Retrieved Adzuna pages represent an empirical sample of active postings; candidate supply, applicant volume, and time-to-hire cannot be measured from job postings alone.
- **Provider Description Snippets & Terms**: Adzuna search responses return truncated description snippets, and full third-party job texts are not redistributed in public sample exports.
- **Windows App Control Host Environment**: On restricted Windows workstations where `.exe`/`.pyd` binaries in `.venv` may be blocked by Application Control policies, run uvicorn via `.\.venv\Scripts\python.exe -m uvicorn ...` rather than `uvicorn.exe`. [`backend/app/agent/__init__.py`](backend/app/agent/__init__.py) also falls back cleanly to Python stdlib `json` if the optional compiled `meteorjson` extension cannot load.
