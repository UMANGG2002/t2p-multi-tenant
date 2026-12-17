# 0008: Extraction

**Status:** accepted

## Context

The model finds services and quantities; code does everything else. Anything uncertain must go
to a person, and nothing the model says may become a price without being checked.

## Decision

### What the model sees

| Part | Contents | Same for every firm? |
|---|---|---|
| Instructions (`prompt.py`) | The task and the rules for uncertainty | Yes. No names, codes, prices or rules. |
| Catalogue | One JSON line per row: `code`, `service`, `quantity_note` | No, built from the caller's own table |
| Transcript | Inside `<transcript>` tags, described as data, not instructions | No |

**Never sent:** prices, rule types, free units. Not sending `free_units` matters: the model
reports "five K-1s" and the pricing rule subtracts the firm's free units. A model that knew
about free units might subtract them itself, and the customer would get the discount twice.

The answer must match the brief's schema exactly (`client_name`, `line_items[code, quantity,
evidence]`, `review_items[reason, evidence]`), validated by Pydantic before use. The
instructions' hash is stored as `PROMPT_VERSION`, so every result records which prompt produced it.

### Reconciliation: nothing the model says is trusted

| Check | If it fails |
|---|---|
| Code is in this firm's table (exact, then ignoring letter case) | `unknown_code` review item |
| Quantity is 1 to 1,000 | `invalid_quantity` review item |
| Evidence really is in the transcript | `ungrounded_evidence` review item |
| Only one line per service | `duplicate_service` review item (for example, two returns for a joint filing) |
| Client name present | `missing_client_name` review item |
| Something was found at all | `nothing_found` review item: a blank proposal never goes out silently |

The model's own review items are kept as `raised_by_model`. Lines are put in the firm's own
fee table order.

### Evidence grounding

Evidence is accepted if its words appear in the transcript, ignoring letter case, curly versus
straight quotes, punctuation, spacing, a dropped speaker label, and `...` joining parts. A
near-match (at least 90% of words, in order) is allowed only:

- **within up to three neighbouring sentences**, so common words such as "I", "my" and "the"
  cannot be stitched together from across a call into a sentence nobody said;
- **if every number in the evidence is in the matched sentences**, because quantities come
  from numbers: "six K-1s" is never accepted when the prospect said "five K-1s".

Both rules were added after probing with altered sentences, and both have tests.

### Checks before any model call

An empty or blank transcript, one over 200,000 characters, or one containing binary data is
refused. So is a firm with an empty fee table (the API turns this into a 409 in the next stage).

## Trade-offs

| Choice | Cost | Why |
|---|---|---|
| Duplicate lines for one service go to review instead of being added up | Some genuine duplicates need a click | Adding them up is how a joint return becomes two returns |
| Grounding rejects paraphrased evidence | A model that paraphrases sends correct items to review | Wrongly accepted evidence is worse than a review; the instructions ask for exact copies |
| The scripted "good answers" for the brief's transcripts live in tests | They do not measure a real model | They prove a correct answer always becomes the correct total; measuring the model is the evaluation stage's job |
