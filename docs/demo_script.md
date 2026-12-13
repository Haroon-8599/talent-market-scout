# Talent Market Scout — 2–3 Minute Live Demo Script

This script is structured for a live technical interview walkthrough using an unseen role and location on demand without hardcoded demo inputs.

---

### 0:00–0:20 — The Recruitment Research Problem
- Recruiters starting a new search often open multiple job boards, manually scan dozens of listings, copy skills into spreadsheets, and guess compensation bands from unverified averages.
- The goal of **Talent Market Scout** is to convert a plain natural-language hiring request (including optional structured filters) into an **evidence-backed talent market report** built from live Adzuna postings, grounded LLM extraction, and deterministic statistics.

---

### 0:20–0:45 — Clear Hiring Request & Real-Time Workflow
1. Open the workspace at **New Research** (`http://localhost:5173`). Point out the live API connectivity indicator in the sidebar (showing `/api/health` readiness without exposing keys or burning Adzuna quota).
2. Enter a clear request (e.g., `Data Analyst, Bangalore.` or an unseen clear role/location provided by the interviewer) and click **Run research**.
3. Show that clear requests skip clarification entirely, generate a validated `SearchPlan`, execute model-driven `search_jobs` tool calls, deduplicate and relevance-filter postings, and stream real execution counters (`Raw fetched`, `Duplicates removed`, `Unique postings`, `Irrelevant removed`, `Relevant`, `Analysed`) plus batch progress.

---

### 0:45–1:15 — Ambiguous or Conflicting Input & Human-in-the-Loop Clarification
1. Click **New search** (note that prior filters and report state reset cleanly for complete run isolation).
2. Submit an ambiguous or conflicting request—such as `Engineer, Texas.` or `Python Developer, Mumbai` paired with a conflicting location filter `USA`.
3. Show that execution genuinely pauses at the LangGraph `human_clarification` node (`execution_status = awaiting_clarification`) **before** generating a search plan or calling the Adzuna Jobs API.
4. Answer the targeted question (or select one of the conflict-resolution options while keeping `Texas` intact), click **Continue research**, and highlight that the run resumes on the **same `thread_id`** via `Command(resume=...)` and `InMemorySaver`.

---

### 1:15–1:45 — Market Brief, Supporting Evidence & Exports
1. Open **Market Brief**: walk through the executive summary, multi-dimensional confidence badges (`Demand`, `Skills`, `Compensation`, `Outlook`), Demand & Posting Activity chart, Employer-Disclosed Compensation Benchmark (explaining how predicted/unknown-provenance/incompatible-currency postings are excluded and never rolled into medians), and normalized Technical/Domain Skills Demand chart.
2. Expand an insight row (`X supporting postings out of Y analysed` → `View 3 example postings`) and click an example posting ID to jump straight to that row in **Job Evidence**, opening the drawer with normalized relevance checks, extracted skills coverage status, salary provenance, and source link.
3. Click **Export JSON** and **Export Markdown** to demonstrate identical validated outputs generated from the same Pydantic `MarketBrief` model.

---

### 1:45–2:30 — LangGraph Architecture, Typed State, Conditional Edges & Tool Calling
1. Switch to **Agent Workflow** and explain the 5 grouped stages in React Flow synced directly to compiled `StateGraph` topology (`/api/runs/graph/topology`) and real per-node durations:
   - **Typed State (`MarketScoutState`)**: Tracks original request, explicit overrides, conflicts, reconciled plan, `add_messages` tool history, cumulative deduplicated postings, and computed metrics.
   - **Conditional Edges**: Validate clarity & conflicts (`clarify` vs `plan`), optional plan review (`review` vs `validate_plan`), tool loop (`tools` vs `normalize`), and bounded search broadening (`broaden` up to max 2 retries when relevant postings < threshold, else `batch`).
   - **Model-Driven Retrieval**: Gemini binds the `search_jobs` LangChain `@tool`, chooses arguments checked deterministically against `SearchPlan`, and stops pagination on duplicates, empty pages, or budget caps.
   - **LLM vs Deterministic Boundary**: Gemini handles intake parsing, borderline title checks, batch skill extraction (wrapped in `<untrusted_job_posting>` prompt-injection tags), and narrative framing; Python/NumPy computes all counts, percentages, salary annualization, percentiles, confidence rules, and demand-side hiring outlook checks.

---

### 2:30–3:00 — Failure Handling & Honest Limitations
- **Run Notes & Node Inspector**: Click any node in **Agent Workflow** or open **Run Notes** in **Market Brief** to show executed queries, search retries, termination reason (`minimum_threshold_met`, `max_search_retries_exhausted`, or `quota_exhausted`), and warnings.
- Highlight practical system boundaries transparently: Adzuna description snippet truncation, low employer salary disclosure rates, 25-call free Adzuna test quota, in-memory `InMemorySaver` checkpoint reset on restart, and the absence of candidate supply data in job postings alone.
