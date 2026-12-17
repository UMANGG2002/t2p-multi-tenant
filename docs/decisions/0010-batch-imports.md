# 0010: Batch imports

**Status:** accepted

## Context

A firm uploads many transcripts at once. Each one needs a model call that can take a minute,
the model can be down, some transcripts are unusable, and the same call often arrives twice.
One bad transcript must never fail the batch, and nothing may be priced twice.

## Decision

### The queue is a table

`POST /imports` stores every transcript as an `import_items` row (state `queued`) and returns
202 at once. Workers take the oldest waiting item with `FOR UPDATE SKIP LOCKED`, set it to
`working` with a lease (`now() + import_lease_seconds`, the database's clock), and see it
through. A worker that dies loses nothing: its lease runs out and another takes the item.

No broker (Redis, SQS) to run, deploy or keep consistent with the database: the item and its
proposal are in the same database, so "priced but not marked done" cannot drift apart.

### Workers and isolation

A worker must find which firms have work before it can enter one firm's scope, and row-level
security forbids a query across firms. One `SECURITY DEFINER` function,
`firms_with_queued_imports()`, returns firm ids and nothing else. It is the only cross-firm
read the application can make. Each item is then processed inside `tenant_tx(firm)`, as a
request would be. Workers take one item per firm per pass, in random firm order, so one firm's
thousand-call import cannot starve the others.

Workers run as threads in the API process (`IMPORT_WORKERS`, default 2), or on their own with
`python -m t2p.tools.worker` (set `IMPORT_WORKERS=0` on the API).

### Uploads: folder or archive

`POST /imports` takes multipart `files` (any number; a `.zip` is opened, folders inside it
kept in the name) or JSON. Each real file becomes exactly one item. OS clutter (`__MACOSX/`,
`.DS_Store`, `._*`, `Thumbs.db`) is left out. A file with no usable text (binary, not UTF-8,
empty, encrypted, damaged) is stored already `failed` as `unreadable_file` with its reason;
only a new upload can fix it, so it cannot be retried. Archives are read without trusting
them: header sizes are not believed (each entry is read with a hard cap), the total unpacked
size is capped against zip bombs, and nothing is written to disk, so `../../etc/passwd` in an
archive is only ever a name. The response carries the brief's summary: `created`,
`skipped_as_duplicate`, `failed`, plus `pending`; `?wait=N` waits for the final one.

### What becomes of an item

| Situation | State | Outcome |
|---|---|---|
| Priced | `done` | (proposal id) |
| Same transcript already a proposal | `skipped` | `duplicate` (+ that proposal) |
| Nearly the same call as a recent proposal | `skipped` | `near_duplicate` (+ that proposal) |
| Uploaded file has no usable text | `failed` (on arrival) | `unreadable_file` |
| Transcript too long or otherwise unusable | `failed` | `invalid_transcript` |
| Firm has no fee table | `failed` | `fee_table_empty` |
| Model down / rate limited / timeout | queued again, up to 3 attempts, then `failed` | `model_failed` |
| Model refused key, invalid output | `failed` at once | `model_failed` |
| A bug | `failed`, and re-raised to the log | `unexpected` (type only) |

`POST /imports/{id}/items/{item}/retry` queues a skipped or failed item again; `force: true`
prices a near duplicate anyway. A `done` item cannot be retried: its proposal exists.

### Near duplicates: simhash, tuned conservatively

Exact repeats are caught by the transcript fingerprint (0009). Near repeats use a 64-bit
simhash over word 3-grams, stored on every proposal at creation. Measured on a ~70-word call:

| Same call, re-exported | bits | Different call | bits |
|---|---|---|---|
| spacing, case, punctuation | 0 | same services, other client | 10 |
| a filler word | 3 | other quantity | 12 |
| a typo, a timestamp prefix | 5 | half the call | 22 |
| **every speaker label stripped** | **14** | unrelated call | 26 |

The threshold is 5. No threshold separates "labels stripped" (14) from "another client" (10),
so reaching for the former would merge two real calls: a lost proposal and understated
revenue. Missing a duplicate costs a person one dismissal. The test suite pins this margin.

The comparison looks at the firm's 500 most recent proposals, not all of them.

## Trade-offs

| Choice | Cost | Why |
|---|---|---|
| Postgres queue, not a broker | Throughput limited by Postgres | Hundreds of model-bound items, not millions; one fewer system and no dual-write |
| Workers in the API process by default | Imports share CPU with requests | One command to run; a separate worker is one setting away |
| Conservative near-duplicate threshold | Heavily re-rendered repeats get through | Wrongly merging two calls is far worse than an extra proposal |
| Last 500 proposals only | An old call re-imported years later is new | Bounded cost per item |
| Same transcript twice in a batch = `duplicate` | No separate "repeated in batch" label | The second copy really is a duplicate of the proposal the first made |
