# Talent Market Scout — Phase 4 Analysis & Structured Market Brief

## LLM vs Deterministic Separation

- **LLM (`Gemini`)**: Semantic relevance checks for borderline titles, sequential per-batch skill extraction (`PostingBatchAnalysisOutput`), and grounded executive narrative synthesis (`MarketBriefNarrativeDraft`).
- **Deterministic Python + NumPy (`backend/app/services/market_analytics.py`)**: Batch splitting by count (`BATCH_SIZE=30`) and estimated token budget (`MAX_BATCH_ESTIMATED_TOKENS=16000`), demand/recency/employer/title distributions, annual salary period normalization (`hourly=2080x`, `weekly=52x`, `monthly=12x`, `annual=1x`), midpoint calculation, NumPy percentiles (`25th`, `50th` median, `75th`) on merged individual salaries, skill alias normalization & once-per-posting counting, confidence tags (`High` / `Medium` / `Low`), and demand-side hiring outlook (`Favourable` / `Competitive` / `Hard to fill`).

## Safeguards & Validation

- **Prompt Injection Defense**: Job posting content is wrapped in `<untrusted_job_posting id="...">` delimiters with strict untrusted-data system instructions and zero tool bindings during extraction and brief synthesis.
- **Anti-Hallucination Checks**: Extracted skills are verified against the posting text; `validate_narrative_draft()` rejects unsupported `posting_id`s or unverified numeric claims and triggers bounded retries (`MAX_LLM_RETRIES`) before falling back to a strictly grounded deterministic brief.
- **Confidence Thresholds**:
  - `High`: `>= 50` supporting postings and adequate data/batch coverage (`>= 80%` batch success; `>= 30%` salary disclosure for compensation).
  - `Medium`: `20–49` supporting postings or `>= 50` postings with moderate coverage gaps.
  - `Low`: `< 20` supporting postings or severe coverage limitations (`< 15%` salary disclosure or `< 50%` batch success).

## Backend API Endpoints

- `GET /api/runs/{thread_id}/metrics`
- `GET /api/runs/{thread_id}/brief`
- `GET /api/runs/{thread_id}/evidence`
- `GET /api/runs/{thread_id}/export?format=json|markdown`
