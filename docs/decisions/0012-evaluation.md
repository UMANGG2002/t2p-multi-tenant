# 0012: Evaluation

**Status:** accepted

Prove extraction is right for *any* firm, not only the two sample firms, and make the proof
repeatable and honest about where it fails.

## Decision

- **Golden set in service terms.** Each case names services by an abstract key, with a
  quantity, never a firm's code or price. `services.json` is the vocabulary. For a given firm
  a case is resolved to that firm's codes and priced with `price_line()` (the application's own
  pricing), so the expected total is exact for any fee table, including that firm's free-unit
  rule. The keys appear in no prompt.
- **Generated firms over the public API.** Random names, codes, prices, rules, and a random
  subset of services, registered through `POST /firms` and `PUT /fee-table` — the same path a
  customer uses, no database shortcut. Codes look nothing like the sample firms', so the model
  must match services by meaning. A service a firm does not offer is expected to become a
  review item, which is how the brief's "firm does not offer this service" case is produced.
- **Scoring reports misses, not just rates.** Line precision/recall, all-or-nothing quantity
  match, exact total match, and review-item recall (including one per unoffered service). Every
  actual miss is listed. Sample and generated firms are separate; three runs show variance.
- **Adversarial and ambiguous cases** (a1–a7) beyond the brief's four: an empty-result call,
  retractions, vague quantities, off-catalogue asks, a prompt injection, a self-correction, and
  implied services. Each targets one failure mode.
- **Tested without a live model.** The scorer, golden translation and firm generation have unit
  tests; the whole harness is driven through the real app with a scripted model, so the loop is
  covered deterministically in CI.

## Trade-offs

| Choice | Cost | Why |
|---|---|---|
| Golden set in service keys, not per firm | A hand-written code map per sample firm | The whole point: one golden set scores every firm |
| Review items matched by keyword | A model could phrase a review so oddly it misses | Exact-text matching would be far more brittle; keywords are listed per case and testable |
| Expected total via the app's own `price_line` | The eval imports application code | A re-implementation could disagree with the product; sharing the one pricing function is the point |
| Fresh firms each run | More sign-ups | A run must never see another run's proposals as duplicates |
| Keyword review matching over an LLM judge | Can't tell a supporting quote from a contradicting one | Kept as a stretch; a judge advises, never deletes a line (see FINDINGS.md) |
