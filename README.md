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

Optional dev UI (React/Vite, local only, not part of the committed repo). With the API running on
port 8000:

```bash
cd ui
npm install   # first time only
npm run dev   # http://localhost:5173, proxies API calls to localhost:8000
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
| `POST /imports` | A folder or `.zip` as multipart `files` (+ optional `label`), or JSON `{"label", "transcripts": [...]}`. 202, priced in the background; `?wait=60` waits and returns the final summary |
| `GET /imports`, `GET /imports/{id}` | Progress and each transcript's outcome |
| `POST /imports/{id}/items/{item_id}/retry` | `{"force": true}` prices a near duplicate anyway |

| `GET /reports/summary` | Count by status, quoted value per month, share that needed review. SQL only |

```bash
curl -s -X POST "localhost:8000/imports?wait=120" -H "Authorization: Bearer $KEY" \
  -F files=@delivery.zip -F label="October delivery"
# {"summary": {"created": 14, "skipped_as_duplicate": 4, "failed": 2, "pending": 0}, "items": [...]}
curl -s localhost:8000/reports/summary -H "Authorization: Bearer $KEY"
```

Send a proposal for signature and simulate the signing provider's callback:

```bash
# Resolve any review items first, then send:
curl -s -X POST localhost:8000/proposals/<id>/send -H "Authorization: Bearer $KEY"

# The signing provider calls back. This script signs the body with the firm's webhook secret:
uv run python -m t2p.tools.send_signing_event \
  --firm-id <FIRM_ID> --secret <WEBHOOK_SECRET> --proposal-id <id> --event signed
# --tamper changes the body after signing: the webhook rejects it with 401.
```

### How two files are judged to be the same call

Checked in this order for every transcript, always within one firm only:

1. **Exactly the same call.** The transcript's fingerprint is the SHA-256 of its text after
   removing what copying changes but speaking does not: Unicode form, line endings, runs of
   spaces, curly versus straight quotes, a byte order mark. The file name is not part of it,
   so the same call re-sent as `call_0001.txt` is caught. Any change to the words, even letter
   case, makes a different fingerprint. A unique `(firm, fingerprint)` constraint makes this
   hold even when two workers race. Result: `skipped`, `duplicate`, pointing at the proposal.
2. **Nearly the same call.** A 64-bit simhash of the transcript's word sequences, compared
   with the firm's 500 most recent proposals. At most 5 differing bits counts as the same call:
   a typo, a filler word or a timestamp prefix stay within 5, while a genuinely different call,
   even the same services for another client, is 10 or more apart. Result: `skipped`,
   `near_duplicate`, and `POST /imports/{id}/items/{item}/retry {"force": true}` prices it anyway.
3. Otherwise it is a new call.

The threshold is deliberately cautious: a transcript re-rendered heavily (every speaker label
stripped) is about 14 bits away, further than a different client's call, so it is let
through. An extra proposal costs a person one deletion; merging two real calls would lose one.
Measurements and reasoning: [0010](docs/decisions/0010-batch-imports.md).

Running the same batch twice creates no new proposals: every readable file is a `duplicate`
the second time, and unreadable files are recorded as failed again with the same reason.

Imports are worked by background threads in the API (`IMPORT_WORKERS`, default 2). To run them
separately: `IMPORT_WORKERS=0` for the API, and `uv run python -m t2p.tools.worker`.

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

## Evaluation

```bash
uv run python -m eval.run --base-url http://localhost:8000 --generated 5 --runs 3
```

Registers fresh firms through the public API, runs every golden transcript (the brief's four,
plus seven adversarial cases) against each, scores the result, and prints sample and generated
firms separately, three runs plus the variance between them, with every miss listed. Details,
scoring and the golden set: [`eval/README.md`](eval/README.md). Where the pipeline fails today
and the first two fixes: [`eval/FINDINGS.md`](eval/FINDINGS.md).

An in-process `POST /evals/runs` / `GET /evals/runs/{id}` pair does the same run and keeps the
per-case detail the CLI discards (transcript, expected vs. actual lines, quoted evidence), for a
small review UI that is not part of the submission. It's not the brief's required command — that
is `eval.run` above — it exists so a run can be watched case by case in a browser against a firm
registered on the spot. Unauthenticated and firm-registering by design, so it's gated behind
`EVALS_ENABLED` (on by default for this exercise; set `EVALS_ENABLED=false` for anything
resembling a real deployment).

## How firm isolation is enforced

Three independent layers, any one of which blocks a cross-firm read or write
(details in [0004](docs/decisions/0004-database-and-isolation.md)):

1. **Row-level security**, forced on every table. Each transaction sets the caller's firm;
   with no firm set, every table is empty.
2. **A runtime role** (`t2p_app`) that is not a superuser, cannot bypass row-level security,
   owns nothing, and cannot change fee table history.
3. **Composite foreign keys** `(firm_id, id)`, so no row can point at another firm's data.

The signing webhook has no API key, yet the same layers protect it: the firm id from the URL
becomes the transaction scope, so a signed event that names another firm's proposal cannot see
it. Removing the explicit firm filter from the query leaves isolation intact, because row-level
security still hides the other firm's rows ([0013](docs/decisions/0013-signing-webhook.md)).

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
| 9 | Batch imports: queue, workers, duplicates, retries (`/imports`) | done |
| 10 | Folder/zip upload, unreadable files, `GET /reports/summary` in SQL | done |
| 11 | Evaluation: golden set, generated firms, scoring, 3-run harness | done |
| 12 | Signing: send, HMAC webhook, idempotency, cross-firm safety (`/webhooks/esign`) | done |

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
- [0010: Batch imports](docs/decisions/0010-batch-imports.md): Postgres queue, uploads, near duplicates
- [0011: Reporting](docs/decisions/0011-reporting.md): SQL-only summary
- [0012: Evaluation](docs/decisions/0012-evaluation.md): service-key golden set, generated firms
- [0013: Signing webhook](docs/decisions/0013-signing-webhook.md): HMAC over raw body, idempotent, firm-scoped

## What I left out, and why

Scope choices made deliberately, to spend the time where the brief weighs it (correctness,
isolation, data handling):

- **No ORM.** SQLAlchemy Core and hand-written SQL migrations. The isolation guarantees live in
  the database (row-level security, a non-superuser runtime role, column-level grants), and an
  ORM would hide exactly the SQL that has to be right. The cost is more explicit queries.
- **No user accounts or roles within a firm.** A firm is one API key (and a webhook secret).
  Per-user auth, sessions and permissions are real product needs but orthogonal to the
  multi-tenancy the brief tests. Keys are hashed; adding users later does not change the schema's
  tenancy.
- **The model picks services, a person prices and approves.** Quantities the model gets wrong,
  and anything off-catalogue or uncertain, go to review rather than being guessed. I did not add
  an automated accept of model output; the whole design keeps the model away from the final
  number. The evaluation's findings ([`eval/FINDINGS.md`](eval/FINDINGS.md)) list where this
  still misses and the first two fixes.
- **Near-duplicate detection is conservative.** A re-export of the same call is caught; a heavily
  re-rendered transcript may slip through as a new proposal. Merging two genuinely different
  calls is worse than one extra proposal a person can delete, so the threshold errs toward
  letting work through ([0010](docs/decisions/0010-batch-imports.md)).
- **Imports run on an in-process worker pool by default.** It scales to hundreds of model-bound
  items, which is the realistic load, not to millions. A separate worker is one setting away
  (`IMPORT_WORKERS=0` plus `python -m t2p.tools.worker`); a dedicated broker (Redis, SQS) would
  be the next step at much higher volume, at the cost of a second system to keep consistent with
  the database.
- **Reporting is one summary endpoint.** Count by status, value per month, share needing review —
  computed in SQL. Arbitrary date ranges, per-service breakdowns and CSV export are easy
  additions on the same shape, not built.
- **The UI is not committed.** A React UI exists for development but is intentionally kept out of
  the repository (the brief asks for the API and a recording, not a front end); it is excluded
  via `.gitignore`. The in-process `/evals` endpoints it drives (see "Evaluation" above) are
  part of the committed API, since they're ordinary application code, not UI.
- **Webhook replay protection is per provider-event-id**, with a body-derived fallback. A
  provider that resends a genuinely new event id for the same signature would be applied twice;
  real providers retry with a stable id, which is handled. A signed-timestamp freshness window
  (reject events older than N minutes) is the natural hardening and is not added.
