# 0006: Fee table API and seeding

**Status:** accepted

## Decision

### `PUT /fee-table` replaces the whole table, atomically

1. The body (a list of rows, or `{"rows": [...]}`) is validated in full by the fee table
   module (0003). Any problem returns 422 `invalid_fee_table` listing every error, and nothing
   is saved.
2. One transaction then locks the firm's row (`SELECT ... FOR UPDATE`), compares the new table's
   content hash with the current version's, and either returns the current version unchanged or
   writes version N+1 with all its rows and moves the firm's pointer to it.

| Situation | Result |
|---|---|
| New or changed table | 200, next version, `changed: true` |
| Identical to the current table | 200, same version, `changed: false`: no new version |
| Empty list | A valid version with no rows; creating a proposal from it later returns 409 |
| Invalid | 422, every problem listed, current table untouched |
| Failure part-way through the write | Everything rolls back; no half-written version |

**Why lock the firm row:** two simultaneous PUTs would otherwise both compute "next version =
N+1" and one would fail on the unique constraint. The lock makes writers take turns, so
versions are always consecutive. A test fires eight writers at once to prove it.

**Why "identical" is not a change:** the brief says every *change* creates a version.
Re-sending the same table (for example re-running the seed tool) should not clutter the history.
Identity is the SHA-256 of the canonical JSON, where row order counts and key order does not.

### `GET /fee-table` reads the current table, or `?version=N` for an earlier one

Versions are append-only (0004), so any version a proposal was priced from can be read back
exactly. A firm with no table gets `version: null` and no rows rather than a 404, because
"no table yet" is a normal state and not an error. Version numbers are per firm: asking for
another firm's version number finds only your own versions.

### Seeding through the public API

`python -m t2p.tools.seed` reads `data/firms/*.json` and, for each firm, calls `POST /firms` and
`PUT /fee-table` over HTTP. It never touches the database, as the brief requires.

- Credentials are saved to `.secrets/firms.json` (git-ignored, created with mode 600, written
  atomically) **straight after sign-up**, before anything else can fail, because they cannot be
  retrieved again.
- Re-running is safe: a saved key that still works is reused, and an unchanged table creates
  no version. If the database was reset, the saved key stops working and the firm is signed up
  again.
- It uses only the standard library, so it runs anywhere Python does.

### A guard against hard-coding

`tests/unit/test_no_hardcoding.py` reads every firm name, service code and price from
`data/firms/` and fails if any of them appears anywhere under `src/`. It caught a sample price
in a docstring while this stage was built.

## Left out

- **No limit on request size.** A very large body is read before the 500-row limit is checked.
  That belongs in the reverse proxy in front of the API (for example `client_max_body_size`);
  batch import (a later stage) will enforce its own limits on uploads.
- **No version list endpoint.** `?version=N` covers audit and traceability; listing versions is a
  small addition if needed.
