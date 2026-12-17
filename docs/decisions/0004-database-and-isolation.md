# 0004: Database access and firm isolation

**Status:** accepted

## Context

"One firm never sees another firm's data" must hold for every firm that signs up, and the
brief asks how it is enforced. A single missed `WHERE firm_id = ...` in application code is the
usual way multi-tenant systems leak.

## Decision: three independent layers

Any one of them blocks a cross-firm read or write on its own.

### 1. Row-level security, forced, failing closed

- Every table carries `firm_id` (except `firms`, which uses `id`). Each has
  `ENABLE` and `FORCE ROW LEVEL SECURITY` and a policy
  `firm_id = (SELECT current_firm_id())`, used both to filter reads (`USING`) and to check
  writes (`WITH CHECK`).
- `current_firm_id()` reads the transaction setting `app.firm_id`. With nothing set it returns
  `NULL`, and `firm_id = NULL` matches no row: **no firm in scope means every table is empty.**
- It uses `NULLIF(..., '')` because after a `SET LOCAL` ends, PostgreSQL reports the setting as
  an empty string on that connection, and casting `''` to `uuid` would raise an error instead
  of matching nothing.
- `tenant_tx(engine, firm_id)` opens a transaction and sets `app.firm_id` with
  `set_config(..., true)`, which is transaction-local. A pooled connection never carries one
  request's firm into the next one, and this works behind PgBouncer in transaction mode.

### 2. A runtime role that cannot get around it

- The API connects as `t2p_app`: not a superuser, `NOBYPASSRLS`, owns no table (owners skip
  row-level security unless it is forced; owning nothing removes that path too).
- These attributes are re-applied on every migration, so a `t2p_app` role created elsewhere in
  the cluster with `BYPASSRLS` cannot keep it.
- Grants are minimal and column-level for updates. `t2p_app` has no `UPDATE` or `DELETE` on
  fee table versions or rows, so **pricing history is append-only**: a proposal priced from
  version N can always be traced to it.
- Migrations run as the owner through a separate URL. `t2p_app`'s password comes from
  `DATABASE_URL` and is applied by `python -m t2p.db.migrate`; it is never in a migration file.

### 3. Composite foreign keys

Child tables reference `(firm_id, id)` of their parent, for example
`fee_table_rows (firm_id, version_id) -> fee_table_versions (firm_id, id)`, and a firm's
current version must be one of its own. Even with row-level security bypassed (as the owner),
the schema refuses a row that points at another firm's data.

### Looking up an API key before the firm is known

Authentication needs one read before any firm is in scope. Instead of a privileged function, a
second `SELECT` policy on `api_keys` shows a row only when its hash equals the transaction
setting `app.api_key_hash`. A request can therefore see the key it presented, and nothing else.

## What row-level security does not protect against

The application sets `app.firm_id` itself, so a compromised application could set any firm. The
layers above protect against **bugs** (a forgotten filter, a wrong join, a copied id), which is
the realistic risk here. API keys are stored only as hashes, so the database alone cannot
be used to act as a firm.

## Other choices

| Choice | Why | Cost |
|---|---|---|
| SQLAlchemy Core, no ORM | Transaction boundaries stay explicit: the model call must happen outside any transaction, and `tenant_tx` must wrap every query. | More hand-written SQL. |
| Synchronous driver (psycopg 3) | Simpler code and tests; FastAPI runs sync endpoints in a thread pool, and slow model calls in batches go to a separate worker. | Fewer concurrent requests per process than async. |
| Migrations as plain SQL in Alembic | Policies, grants and checks are SQL anyway; a reviewer reads one file. | No autogenerate. |
| `gen_random_uuid()` ids | Works on PostgreSQL 16 and 18. | Not time-ordered like `uuidv7()`; irrelevant at this scale. |
| Tests discover tables from the catalogue | A new table is automatically checked for forced row-level security, a policy, a `firm_id`, and invisibility without a firm. | None. |

Integration tests create a fresh database per session. Locally they skip with a hint if
PostgreSQL is not running; in CI (`T2P_REQUIRE_DB=1`) that is a failure.
