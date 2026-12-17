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
docker compose up -d postgres   # Postgres 18 for integration tests
uv run pytest      # run all tests (integration tests skip with a hint if Postgres is down)
uv run pytest -m "not integration"          # pure tests only, no database needed
uv run pytest tests/unit --cov=t2p.domain   # domain tests with branch coverage (expect 100%)
docker compose up --build   # Postgres 18, migrations, then the API on http://localhost:8000/docs
```

## Try it

```bash
docker compose up --build -d
uv run python -m t2p.tools.seed     # registers data/firms/*.json through the public API
```

The seed tool prints each firm's id and fee table version, and saves the API keys and webhook
secrets to `.secrets/firms.json` (git-ignored). Running it again reuses those firms.

To sign up a firm by hand:

```bash
curl -s -X POST localhost:8000/firms -H 'content-type: application/json' \
  -d '{"name": "My Firm", "contact_email": "me@firm.example"}'
# Save api_key and webhook_secret from the response: they are shown only once.

curl -s -X PUT localhost:8000/fee-table -H "Authorization: Bearer <api_key>" \
  -H 'content-type: application/json' --data @<(python3 -c \
  "import json; print(json.dumps(json.load(open('data/firms/ridgeway.json'))['fee_table']))")

curl -s localhost:8000/fee-table -H "Authorization: Bearer <api_key>"
```

Or open http://localhost:8000/docs, sign up, then press **Authorize** and paste the key.

With a model configured (next section), turn a transcript into a proposal:

```bash
KEY=<api_key>
curl -s -X POST localhost:8000/proposals -H "Authorization: Bearer $KEY" \
  -H 'content-type: application/json' \
  --data "$(python3 -c "import json; print(json.dumps({'transcript': open('tests/fixtures/transcripts/t4.txt').read()}))")"

curl -s localhost:8000/proposals -H "Authorization: Bearer $KEY"                # list
curl -s localhost:8000/proposals/<id>/document -H "Authorization: Bearer $KEY"  # Markdown
curl -s "localhost:8000/proposals/<id>/document?format=html" -H "Authorization: Bearer $KEY"
```

| Endpoint | What it does |
|---|---|
| `POST /proposals` | Transcript in, priced proposal out (`draft` or `needs_review`). Same call again returns the existing one |
| `GET /proposals` | Newest first, `?status=`, `?limit=`, `?cursor=` |
| `GET /proposals/{id}` | Lines, review items, totals (US cents), fee table version, model used |
| `PATCH /proposals/{id}/line_items` | `{"change": [{"line_id", "quantity"}], "remove": [line_id], "add": [{"code", "quantity"}]}` |
| `POST /proposals/{id}/review_items/{item_id}/resolve` | `{"note": "..."}`; the last one makes the proposal a draft |
| `GET /proposals/{id}/document` | `?format=markdown` (default) or `html` |

## Choosing the model

The provider and model are configuration only. Put them in `.env` (see `.env.example`):

```bash
LLM_MODEL=anthropic:<model>      # or openai:<model>, google-gla:<model>, groq:<model>, ...
ANTHROPIC_API_KEY=...            # that provider's usual key variable
```

Any OpenAI-compatible endpoint works with `LLM_MODEL=openai-compatible:<model>`,
`LLM_BASE_URL` and `LLM_API_KEY`. Check a configuration before using it:

```bash
uv run python -m t2p.tools.llm_check
```

## How firm isolation is enforced

Three independent layers, any one of which blocks a cross-firm read or write
(details in [0004](docs/decisions/0004-database-and-isolation.md)):

1. **Row-level security**, forced on every table. Each transaction sets the caller's firm;
   with no firm set, every table is empty.
2. **A runtime role** (`t2p_app`) that is not a superuser, cannot bypass row-level security,
   owns nothing, and cannot change fee table history.
3. **Composite foreign keys** `(firm_id, id)`, so no row can point at another firm's data.

## Build status

| Stage | Module | Status |
|---|---|---|
| 0 | Scaffold, Docker, CI | done |
| 1 | Pricing rules (`src/t2p/domain/pricing`) | done |
| 2 | Fee tables (`src/t2p/domain/fee_table`) and sample firms (`data/firms`) | done |
| 3 | Database, migrations and firm isolation (`src/t2p/db`) | done |
| 4 | Sign-up, API keys and authentication (`POST /firms`, `GET /firm`) | done |
| 5 | Fee table API (`PUT`/`GET /fee-table`) and seeding the sample firms | done |
| 6 | Model gateway: provider from configuration, retries, `llm_check` (`src/t2p/llm`) | done |
| 7 | Extraction: prompt, evidence check, reconciliation (`src/t2p/domain/extraction`) | done |
| 8 | Proposals: create, list, edit, resolve review items, render (`/proposals`) | done |

## Design decisions

Short records of each non-obvious choice live in [`docs/decisions/`](docs/decisions/):

- [0001: Stack and model framework](docs/decisions/0001-stack.md)
- [0002: Pricing rules](docs/decisions/0002-pricing-rules.md), including how to add a rule type
- [0003: Fee table validation](docs/decisions/0003-fee-table-validation.md)
- [0004: Database access and firm isolation](docs/decisions/0004-database-and-isolation.md)
- [0005: Sign-up, API keys and webhook secrets](docs/decisions/0005-sign-up-and-authentication.md)
- [0006: Fee table API and seeding](docs/decisions/0006-fee-table-api-and-seeding.md)
- [0007: Model gateway](docs/decisions/0007-model-gateway.md)
- [0008: Extraction](docs/decisions/0008-extraction.md)
- [0009: Proposals](docs/decisions/0009-proposals.md): price snapshots, one total, duplicates
