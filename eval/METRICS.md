# Evaluation metrics

What the firm-facing evaluation (the **Evaluations** page, `/evals/*`) measures, and how. The
tables below are generated from `METRIC_DEFINITIONS` in
`src/t2p/services/evaluation_scoring.py`, the same list the API serves at `GET /evals/metrics`
and the UI shows in its Metrics tab. A test fails if a computed metric is missing here.

## The two evaluation types

Both run the real pipeline on each case: extract with the model, price with the firm's fee
table (the same code `POST /proposals` uses), then compare with the case's expectation
resolved to the firm's own codes and prices.

| | Deterministic Evaluation | LLM-as-a-Judge Evaluation |
|---|---|---|
| API `kind` | `deterministic` | `llm_judge` |
| A case **passes** when | it is *perfect*: every expected line at the right quantity, no extra or forbidden line, total exact to the cent, every expected review item raised | the judge supports every proposed line and every raised review item |
| Model calls per case | extraction + review matching (only if the case expects review items) | the same, plus one judge call per line and per raised review item |
| Purpose | Is the answer right? | Is the answer *grounded*: does the quoted evidence really say so? |

A case is an **error** (not a fail) when the pipeline could not answer: a model call failed, the
transcript was rejected, the review matcher or a judge call failed. Errors are kept out of the
quality rates (they would otherwise read as wrong answers) and counted in `error_rate`.

The judge is advisory: it never changes a proposal or a deterministic number. The only model
judgement in a Deterministic Evaluation is review matching, because a review item is free text
and a paraphrase is not a miss.

## Metrics in both types

| Metric | Better | What it means | How it is calculated |
|---|---|---|---|
| **Pass rate** (`pass_rate`) | higher | Share of cases whose outcome is pass. In a Deterministic Evaluation a case passes only when it is perfect; in an LLM-as-a-Judge Evaluation it passes when the judge supports every line and every raised review item. | cases with outcome = pass ÷ cases in the run |
| **Perfect cases** (`perfect_rate`) | higher | A case is perfect when every expected line is present at the right quantity, no other line is proposed, the total matches to the cent, every expected review item is raised and the pipeline did not error. | perfect cases ÷ cases |
| **Recall** (`mean_recall`) | higher | How much of what should be billed was billed. A line counts as correct only when the expected code appears at the expected quantity. | per case: correct lines ÷ expected lines (1.0 when nothing is expected and nothing is proposed); then the mean over cases with a defined value |
| **Precision** (`mean_precision`) | higher | How much of what was billed should have been. Extra, forbidden and wrong-quantity lines all lower it. | per case: correct lines ÷ proposed lines (1.0 when nothing is expected and nothing is proposed); then the mean over cases with a defined value |
| **F1** (`f1`) | higher | One number balancing precision and recall. | 2 × mean precision × mean recall ÷ (mean precision + mean recall) |
| **Quantities right** (`quantity_match_rate`) | higher | Share of cases where every expected line is present at exactly the expected quantity (extra lines do not count against it). | cases with no missing and no wrong-quantity line ÷ cases that did not error |
| **Total exact** (`total_match_rate`) | higher | Share of cases whose proposal total equals the expected total to the cent. The expected total is priced by the same code the application prices with. | cases with actual total = expected total ÷ cases that did not error |
| **Mean total error** (`mean_abs_total_error_cents`) | lower | How far off the totals are, in money. | mean of |actual total − expected total| over cases that did not error |
| **Review recall** (`review_recall`) | higher | Share of expected review items the pipeline actually raised. Expected items include one per service the case needs that the firm does not offer. Matching is done by the model, because a review is free text. | expected review items matched by a raised one ÷ expected review items |
| **Forbidden lines** (`forbidden_violation_rate`) | lower | Share of cases that billed a service the case says must not appear (a retracted, injected or invented service). | cases with at least one forbidden line ÷ cases that did not error |
| **Error rate** (`error_rate`) | lower | Share of cases where the pipeline (or the judge) failed to produce an answer: a model call error, a rejected transcript, an empty fee table. | cases with outcome = error ÷ cases |
| **Mean latency** (`mean_latency_ms`) | lower | Wall-clock time to run one case end to end, model calls included. | mean of per-case duration |
| **p95 latency** (`p95_latency_ms`) | lower | The slow tail: 95% of cases finished at least this fast. | 95th percentile (nearest rank) of per-case duration |

## Metrics only in LLM-as-a-Judge Evaluation

| Metric | Better | What it means | How it is calculated |
|---|---|---|---|
| **Evidence supported** (`evidence_support_rate`) | higher | Share of proposed lines whose quoted evidence the judge says genuinely supports the service at that quantity. | lines judged supported ÷ lines judged (judge call failures excluded) |
| **Reviews justified** (`review_justification_rate`) | higher | Share of raised review items the judge says are supported by their evidence and are something a person really must decide. | review items judged supported ÷ review items judged |
| **Overall support** (`overall_support_rate`) | higher | Lines and review items together. | (supported lines + supported review items) ÷ everything judged |
| **Disputed cases** (`disputed_case_rate`) | lower | Share of cases where the judge disputed at least one line or review item. | cases with ≥ 1 unsupported verdict ÷ cases that did not error |
| **Judge catches known-bad** (`judge_agreement_on_known_bad`) | higher | A check on the judge itself: of the lines the deterministic comparison already proved wrong (extra, forbidden or wrong quantity), how many the judge also disputed. A judge that waves those through is rubber-stamping, and its support rates mean little. | known-bad lines the judge disputed ÷ known-bad lines judged |
| **Judge call failures** (`judge_call_failures`) | lower | Judge calls that errored. Their verdicts are left out of every rate above and the case's outcome is error, so an outage never reads as a dispute. | count of failed judge calls |

## What every run records

So runs can be compared as a benchmark of model, prompt and code quality, each run stores:

- `kind`: Deterministic Evaluation or LLM-as-a-Judge Evaluation
- `model`: the model that extracted (and judged)
- `prompt_version`: hash of the extraction instructions; `judge_version`: hash of the judge's
- `code_version`: `T2P_CODE_VERSION`/`GIT_SHA` if set, else the git commit plus a short hash
  of uncommitted changes under `src/` and `eval/`
- `fee_table_version` and `mapping_fingerprint`: which prices and which service mapping
  the expectations were resolved with
- `label` (free text, e.g. "temperature 0"), the case list, timings, pass/fail/error
  counts and every metric above
- one stored result per case: expected and actual lines, totals, review matches, judge
  verdicts, misses, duration, outcome, and its triage (classification, inbox status, note)

A failing or erroring case result opens in the **Failed Cases Inbox** until it is resolved
(accepting the agent's behaviour resolves it).

## Case tags

Every case carries one tag, which describes it and has no effect on scoring:
`golden` (clear, realistic call), `adversarial` (retractions, self-corrections, prompt
injection), `ambiguous` (vague quantities that must go to review), `edge_case` (implied or
off-catalogue services, discounts, future work), `negative` (nothing should be billed).
Cases come from the shared golden files, from a firm's own edits, from cases written by hand,
or are generated by the model (`POST /evals/cases/generate`). Generated cases are marked
`generated` until someone reviews them.
