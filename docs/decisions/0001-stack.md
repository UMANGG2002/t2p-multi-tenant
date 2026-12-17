# 0001: Stack and model framework

**Status:** accepted

## Decision

| Layer | Choice |
|---|---|
| Language | Python 3.13, dependencies locked with `uv` (hashes in `uv.lock`) |
| HTTP | FastAPI + Uvicorn |
| Validation and config | Pydantic v2, pydantic-settings |
| Database | PostgreSQL 18 |
| SQL | SQLAlchemy 2.0 Core (no ORM) with psycopg 3, migrations in Alembic |
| Model calls | Pydantic AI behind our own `ModelGateway` interface |
| Tests | pytest, Hypothesis, testcontainers (real Postgres), httpx |
| Commands | `uv` and `pytest` only; no Makefile or extra tooling |

## Why

- **One validation library everywhere.** Requests, fee tables, model output and config are all
  Pydantic models, so a rule is written once.
- **SQLAlchemy Core, not the ORM.** Transaction boundaries must be explicit: the model call has to
  happen outside any transaction, and row-level security is set per transaction. The ORM's implicit
  flushes hide both.
- **Pydantic AI for model calls.** The reviewers choose the provider and key, so the provider must be
  pure configuration (`LLM_MODEL=provider:model`). Pydantic AI supports the major providers and any
  OpenAI-compatible endpoint, and returns output validated against our schema. We still validate it
  ourselves afterwards.
- **Not LiteLLM.** It was published to PyPI with malicious code twice in 2026 (March and October).
  This service holds the reviewers' API key, so that history is the wrong risk to take.
- **Not LangGraph.** Extraction is a single model call; a graph framework adds concepts without
  adding control.

## Consequences

- Provider SDK retries are switched off; retries are ours, so behaviour is the same on every provider.
- Upgrading Pydantic AI touches only the gateway module.
