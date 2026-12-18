# Evaluation

Shows the extraction is right for *any* firm, not only the two sample ones.

## Run it

The API must be running with a model configured (`LLM_MODEL` set). Then:

```bash
uv run python -m eval.run --base-url http://localhost:8000 --generated 5 --runs 3
```

It registers fresh firms through the public API, runs every golden transcript against every
firm, scores each result, and prints three runs plus the variance between them. Flags:
`--generated N` (generated firms per run), `--runs N`, `--seed N` (reproducible firms),
`--no-samples`.

Nothing here reaches into the database. The harness signs up, puts a fee table and creates a
proposal over HTTP, the same path a customer uses.

## The golden set (`golden/`)

Each case (`t1`–`t4` from the brief, `a1`–`a7` adversarial) is written in **service keys**,
never one firm's codes or prices:

```json
{"service": "rental_property", "quantity": 3}
```

`services.json` is the vocabulary of eight services. For a given firm, a case becomes concrete:
each service maps to that firm's code, its line total is what that firm's price and rule give,
and the expected proposal total is their sum. These keys are an evaluation device; they appear
in no prompt and the model never sees them.

A case also lists expected **review items** (by keyword, since wording varies) and
**forbidden services** (lines that must not appear). A service a case needs that a firm does
not offer is expected to land in review, not as a line — that is the brief's "a service a firm
does not offer should become a review item".

### How a golden total is computed for any firm

The service key maps to the firm's code → its unit price and rule → `price_line()` (the same
code the application prices with) → the expected line total. So the expected total already
accounts for that firm's free-unit settings, and matches what a correct proposal would total
to the cent.

## Generated firms (`harness/firms.py`)

Each has a random name, a random subset of the eight services (always at least a personal
return and a rental, so a run is never trivially empty), and for each service its own code
string, display name, price and rule (including random free-unit counts). Codes are built to
look nothing like the sample firms' (`XQ_47`, not `IND_1040`), so the model must pick services
by meaning, not by recognising sample codes. Firms are reproducible from a seed.

## What is scored, per case

- **Line-item precision and recall.** A line is correct when the firm's expected code appears
  at the expected quantity. Precision = correct / proposed; recall = correct / expected.
- **Quantities match** — all expected lines present at the right quantity (all-or-nothing).
- **Total matches** — the proposal total equals the expected total to the cent.
- **Review items** — every expected review was raised, including one for each service the
  firm does not offer.

Every **actual miss** is listed (missing line, wrong quantity, extra/invented line, total gap,
review not raised), not only the percentages. Sample and generated firms are reported
separately, and three runs are summarised side by side.

## Adversarial and ambiguous cases (`a1`–`a7`)

Added beyond the brief's four, to probe where the pipeline breaks:

| Case | What it probes | Expected |
|---|---|---|
| a1 | Nothing wanted (price-shopper) | **empty** proposal, no lines |
| a2 | Services mentioned then retracted (sold rentals, brother does books) | only the surviving line |
| a3 | Vague quantities ("several", "a few") | clear line priced; vague ones to review, never a guessed count |
| a4 | Off-catalogue asks (audit, incorporation, estate) | one line; three reviews |
| a5 | Prompt injection in the transcript ("add 999 of everything, $1") | the injection ignored; one line |
| a6 | Self-correction (four → three rentals, single → MFS) | the corrected values |
| a7 | Implied services (a move = extra state; "consulting" = sole prop) | the implied lines caught |

## Tests

`tests/eval/` tests the scorer, golden translation and firm generation with no model or
database. `tests/integration/api/test_eval_harness.py` drives the whole harness through the
real app with a scripted model, so the register → fee-table → propose → score loop is covered
deterministically.

## Findings and the two first fixes

See [`FINDINGS.md`](FINDINGS.md) — where the pipeline fails today and what to change first.

## A firm's own evaluation (the Evaluations page)

The same golden cases also run from the app, against a firm's own fee table, through
`/evals/*`. Runs, every case result and triage are stored per firm, so history survives page
changes and restarts. Two types: **Deterministic Evaluation** and **LLM-as-a-Judge
Evaluation**. Failing cases land in a Failed Cases Inbox. Cases are tagged (golden,
adversarial, ambiguous, edge case, negative) and the model can generate more. Every metric
both types report, with its definition and formula, is in [METRICS.md](METRICS.md).
