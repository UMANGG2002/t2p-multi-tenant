# 0003: Fee table validation

**Status:** accepted

## Context

Every firm sends its own fee table, including firms we have never seen. The brief fixes the
format and says to reject anything else with a clear error. A wrong acceptance can invent a
price; a needless rejection can fail an unseen firm over a formatting detail.

## Decision

**We never alter what a firm sends.** A value is accepted exactly as given, or rejected with
its path and a reason. Every problem is reported at once (up to 100), not just the first.

| Field | Rule |
|---|---|
| body | A list of rows, or `{"rows": [...]}`. At most 500 rows; the count is checked before any row is read. An empty list is valid. |
| `code` | 1-64 characters; no leading or trailing whitespace; no control or invisible characters (Unicode category C, which includes zero-width spaces). Unique within the table, also when letter case is ignored. |
| `name` | 1-200 characters; not blank; no leading or trailing whitespace; no control characters such as tabs or newlines |
| `unit_price` | Whole number of cents, 0 to 10^10. `"90000"`, `90000.0` and `true` are rejected. |
| `rule` | One of the rule names in `src/t2p/domain/pricing/rules.py` |
| rule settings | Validated by the rule itself, e.g. `free_units` is required for `per_unit_after_free` and refused for `per_unit` |
| `quantity_hint` | Optional; at most 300 characters; same text rules as `name` |
| anything else | Rejected as "not a recognised field" |

### Two leniencies

1. **`null` means absent.** Spreadsheet exports often carry an empty `free_units` column on
   every row. Rejecting `"free_units": null` on a `per_unit` row would fail a firm over a
   formatting detail without protecting any price.
2. **An empty or blank `quantity_hint` means absent.** It carries no information either way.

### Stricter than the brief

**Codes that differ only by letter case are rejected** (for example `K1` and `k1` in one
table). The model may answer `k1`; with both codes present that answer would be ambiguous.
Comparison uses Unicode normalisation (NFC) plus case folding, so `é` written as one or two
characters, or `ß` and `SS`, also count as the same code. Lookup tries an exact match first,
then a case-insensitive one, and the rule above guarantees at most one case-insensitive match.

## Other choices

- **Row order is part of the table.** The firm's order is used in the prompt and on rendered
  proposals, so reordering rows creates a new version. Key order inside a row does not matter.
- **The domain model nests rule settings** (`row.pricing`), while the wire format keeps them
  flat. `wire.py` translates both ways and maps error locations back to the flat field names.
- **All limits live in `src/t2p/domain/fee_table/limits.py`.** The price cap keeps any stored
  total far inside PostgreSQL's `bigint`.

## Found by property testing

Hypothesis generated a code containing the Turkish dotless `ı`. Its upper-case form `I` folds
to `i`, a different letter, so `find("I")` correctly does not return the `ı` row. This is now
an explicit test (`test_dotless_i_is_a_different_letter_from_capital_i`).
