# Talent Market Scout — Phase 3 Retrieval, Deduplication & Filtering

## Implemented Capabilities

1. **Provider Interface & Adzuna Client (`backend/app/services/jobs_provider.py`, `backend/app/services/adzuna_client.py`)**:
   - `JobsProvider` protocol with `AdzunaClient` as the primary implementation (`us` and `in` markets).
   - Thread-safe `QuotaTracker` enforcing a configurable live request budget (`LIVE_REQUEST_BUDGET=25`), tracking rate limits, errors, and duplicate queries blocked.
   - Error handling: permanent 401/403 auth errors fail fast without retry (`AdzunaAuthError`); HTTP 429 respects `Retry-After` headers; HTTP 5xx and timeouts retry up to `MAX_API_RETRIES`; invalid country codes and malformed JSON fail cleanly without secret leakage.

2. **Normalized `JobPosting` Schema (`backend/app/schemas/jobs.py`)**:
   - Captures `provider_job_id`, `title`, `employer`, `location`, `country`, `posting_date`, `description`, `salary_min`, `salary_max`, `salary_currency`, `salary_period` (`"annual"` per Adzuna API documentation when salary bounds exist, else `"unknown"`), `salary_prediction_status` (`"explicit"` / `"predicted"` / `"unknown"`), `employment_type`, `source_provider`, and `original_url`.
   - Missing provider fields remain `None` / `"unknown"` and are never fabricated.

3. **Model-Driven LangChain `search_jobs` Tool (`backend/app/tools/job_search.py`)**:
   - `@tool("search_jobs", args_schema=SearchJobsInput)` bound to Gemini via `llm.bind_tools()`.
   - `validate_tool_args_against_plan()` enforces approved `country`, consistent `location`, aligned `job_title`, bounded `page` (`MAX_PAGES_PER_QUERY`), bounded `results_per_page` (`RESULTS_PER_PAGE_LIMIT`), and bounded `max_days_old`.
   - Duplicate normalized query detection prevents redundant API calls within a run.

4. **Conservative Deduplication & Relevance Filtering (`backend/app/services/posting_processing.py`)**:
   - Deduplicates by `(source_provider, provider_job_id)`, canonicalized URL (stripping tracking query params), and conservative fingerprint (`country + title + employer + location + description` prefix) so distinct vacancies at the same employer with the same title are preserved.
   - Evaluates `role`, `location`, `seniority`, and `work_mode` compatibility; missing optional metadata is preserved as `"unknown"` rather than treated as a mismatch; borderline titles are classified via bounded structured LLM output.

5. **Bounded Search Broadening (`backend/app/agent/nodes.py`)**:
   - Conditional edge `route_posting_sufficiency` routes to `broaden_search` when relevant postings are below `minimum_relevant_posting_threshold`:
     - **Retry 1**: expands equivalent job titles and relaxes narrow keywords.
     - **Retry 2**: expands `max_days_old` and uses broader relevant parameters.
   - Never exceeds 2 search-broadening retries, never alters requested geography/seniority/work_mode, accumulates deduplicated postings across attempts, and proceeds with available evidence plus documented warnings if threshold remains unmet.
