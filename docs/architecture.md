# Talent Market Scout — Phase 1 Architecture

## Overview

Talent Market Scout converts natural-language hiring requests into evidence-backed talent market intelligence reports using LangGraph, LangChain, Google Gemini, and live job postings from the Adzuna Jobs API.

Phase 1 establishes the project foundation, configuration management, secret-redacting logging, FastAPI health API, reusable Gemini LLM factory, Adzuna API connectivity/validation client, and a minimal React + Vite + TypeScript frontend connected to the backend health endpoint.

## Monorepo Layout

```text
talent-market-scout/
├── backend/
│   ├── app/
│   │   ├── agent/      # LangGraph state & graph orchestration (Phase 2+)
│   │   ├── api/        # FastAPI route handlers
│   │   ├── core/       # Settings, secret-redacting logging, LLM factory
│   │   ├── prompts/    # Structured prompt templates (Phase 2+)
│   │   ├── schemas/    # Pydantic request/response & provider schemas
│   │   ├── services/   # External provider clients (Adzuna)
│   │   ├── tools/      # LangChain tool bindings (Phase 2+)
│   │   └── main.py     # FastAPI app & CORS setup
│   ├── tests/          # Pytest unit & API tests (using synthetic fixtures)
│   └── requirements.txt
├── frontend/           # React + TypeScript + Vite + Tailwind CSS UI
├── samples/            # Sample natural-language hiring prompts
├── docs/               # Architecture and phase documentation
├── scripts/            # Standalone verification scripts (Gemini & Adzuna)
├── .env.example        # Documented environment variable template
└── .gitignore
```

## Security & Quota Guardrails

- **Secrets**: Credentials (`GOOGLE_API_KEY`, `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`) are loaded via Pydantic `SecretStr` from `.env` or environment variables, never hardcoded, never returned by API endpoints, and automatically scrubbed from logs and exception messages by `SecretRedactingFilter` and `redact_text()`.
- **CORS**: Explicit frontend origins only (`http://localhost:5173`, `http://127.0.0.1:5173` by default).
- **Adzuna API Quota**: The test account has a strict 25-call quota. `scripts/verify_adzuna.py` issues at most 2 live requests (one for `us`, one for `in`), while automated unit tests use `httpx.MockTransport` with synthetic payloads.
