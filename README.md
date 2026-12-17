# Mini T2P

A multi-tenant service that turns sales-call transcripts into priced proposals for accounting firms.
Any firm can sign up, enter its own fee table and create proposals, with no code change.

Four guarantees shape every module:

1. **Prices are never invented.** The model finds services and quantities; code does the arithmetic.
2. **One firm never sees another firm's data.**
3. **Anything uncertain goes to a person** as a review item, never a guess.
4. **A fee table is data, not code**, and changing it never rewrites an existing proposal.

## Quick start

```bash
uv sync --frozen   # install the exact locked dependencies into .venv
uv run pytest      # run all tests
uv run pytest tests/unit --cov=t2p.domain   # domain tests with branch coverage (expect 100%)
docker compose up --build   # Postgres 18 + API on http://localhost:8000 (docs at /docs)
```

## Build status

| Stage | Module | Status |
|---|---|---|
| 0 | Scaffold, Docker, CI | done |
| 1 | Pricing rules (`src/t2p/domain/pricing`) | done |
| 2 | Fee tables (`src/t2p/domain/fee_table`) and sample firms (`data/firms`) | done |

## Design decisions

Short records of each non-obvious choice live in [`docs/decisions/`](docs/decisions/):

- [0001: Stack and model framework](docs/decisions/0001-stack.md)
- [0002: Pricing rules](docs/decisions/0002-pricing-rules.md), including how to add a rule type
- [0003: Fee table validation](docs/decisions/0003-fee-table-validation.md)
