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
```

## Build status

| Stage | Module | Status |
|---|---|---|
| 0 | Scaffold | done |

## Design decisions

Short records of each non-obvious choice live in [`docs/decisions/`](docs/decisions/).
