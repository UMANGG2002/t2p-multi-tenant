# 0009: Proposals

**Status:** accepted

## Context

A transcript becomes a stored, priced proposal that an advisor reviews and edits. The brief
requires that changing a fee table never alters an existing proposal, that the total and the
rendered document can never disagree, and that another firm's proposal gets a 404.

## Decision

### Creating a proposal: two short transactions around the model call

```
POST /proposals {transcript}
  check the transcript (empty, too long, binary → 422)
  T1  same call already stored? → return it (200)
      pin the current fee table version (none or empty → 409)
  model call, outside any transaction (fails → 502/503, nothing stored)
  reconcile (unknown codes, bad quantities, ungrounded evidence → review items)
  price each line in code from the pinned version
  T2  insert proposal + lines + review items (lost a race → return the winner, 200)
```

No connection or lock is held while the model thinks, which can take a minute.

### A proposal keeps its own copy of every price

Each line stores the code, name, unit price, rule and rule settings it was priced with, and
the proposal records the fee table version. Edits reprice a line from **its own copy**, never
from the current fee table. Added services come from the **pinned version**, so every line on
a proposal uses the same prices. The runtime role cannot update a line's price columns at all
(column-level grants), so this holds even if the code had a bug.

If the fee table changes while the model is thinking, the proposal still uses the version the
model was shown: its codes were chosen from that catalogue.

### One total

`Proposal.total` is the sum of the stored line totals, and it is the only place a proposal's
total is added up. The JSON response and both document formats read it from the same loaded
`Proposal`. Each line total is computed by `price_line` when its quantity is set and stored,
so reports (next stage) can sum totals in SQL without repeating the pricing rules there.

### Status

`needs_review` while any review item is open, otherwise `draft`. Resolving a review item takes
a short note; resolving the last one makes the proposal a draft. Editing lines does not change
the status.

### Duplicate calls

A transcript's fingerprint is the SHA-256 of its text after normalising what copying changes
without changing the words: Unicode normal form, line endings, runs of whitespace, curly versus
straight quotes, a byte order mark. Letter case and every word still count, because treating a
different call as a duplicate would silently drop it. A unique `(firm_id, fingerprint)`
constraint decides, so concurrent requests store one proposal. The same transcript at two
different firms is two proposals.

### Editing

`PATCH /proposals/{id}/line_items` takes `change` (quantities), `remove` (line ids) and `add`
(codes from the pinned version). All edits are checked together and applied all-or-nothing;
every problem is reported with its path (`change[1].quantity`). The proposal row is locked
for the edit, so concurrent edits run one after another. `revision` goes up on every change;
sending `expected_revision` turns a lost update into a 409.

### Errors from the model

| Failure | Response |
|---|---|
| Rate limited, timeout, unavailable, deadline | 503 `model_unavailable` with `Retry-After` |
| Invalid output, authentication, model not found, refused | 502 `model_call_failed` |

Both carry `failure_kind`. The provider's own message is logged, never returned: it can
contain account details.

### Documents

`GET /proposals/{id}/document?format=markdown|html`. Open review items come first, then the
services table and total, then resolved items with their notes. Everything that came from a
firm, a client or the model is escaped: HTML with `html.escape`, Markdown by escaping every
character that could start formatting, a link, an image, code or a table cell, and turning
`<` and `&` into entities. The HTML response also sends a `Content-Security-Policy` that allows
no scripts or outside resources.

## Trade-offs

| Choice | Cost | Why |
|---|---|---|
| Line totals stored, not recomputed on read | A change to a rule's code does not reprice old proposals | That is the requirement: existing proposals never change. It also lets reports sum in SQL |
| Removed lines are deleted, not kept with a removed flag | No history of edits | The brief needs the current proposal; an edit log can be added without changing this table |
| Added services only from the pinned version | An advisor cannot add a service the firm introduced later | Mixing versions on one proposal would make its prices impossible to trace |
| Same transcript returns the existing proposal, even after a fee table change | Re-pricing a call means a new transcript or a future "re-price" action | Never creating a duplicate is a brief requirement; re-pricing silently would rewrite history |
| Client name cannot be edited yet | A missing name is fixed by resolving its review item with a note | Keeps the edit surface to what the brief asks; easy to add |
