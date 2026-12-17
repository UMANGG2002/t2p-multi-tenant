# 0002: Pricing rules

**Status:** accepted

## Context

Prices must never come from the model. Two rule types exist today, and the brief says a third
will be added during the live review, so adding one must be a small, safe change.

## Decision

- **Each rule is an immutable Pydantic class** holding its settings (for example `free_units`)
  and its formula (`charge()`). Settings are validated strictly: `"2"`, `2.0` and `True` are
  rejected, as is a setting that belongs to another rule.
- **The list of rules is written out explicitly** in `PricingRule` in
  `src/t2p/domain/pricing/rules.py`. No decorator registration or import-time discovery:
  a reviewer can see every rule in one place.
- **`price_line()` is the only entry point for pricing.** It rejects bad input (including
  `True` as a quantity, since `bool` is an `int` in Python) and refuses a total that is not a
  non-negative `int`, so a buggy rule cannot produce a price.
- **Money is integer cents.** Neither rule divides, so results are exact. A future rule that
  divides must state its rounding in its docstring.
- **The formula lives only in Python**, not repeated in a SQL CHECK constraint. Keeping one
  implementation makes new rules (for example tiered pricing) easy. Arithmetic is covered by
  example, property and contract tests instead; the database will still enforce that a stored
  line total is non-negative.

## Adding a rule type

1. Add a subclass of `PricingRuleBase` in `rules.py` with a `rule: Literal["..."]` field,
   its settings, `charge()` and `describe()`.
2. Add it to the `PricingRule` union in the same file.
3. Add a strategy for it to `RULE_STRATEGIES` in `tests/strategies.py`. Until you do,
   `test_every_rule_type_has_a_test_strategy` fails, so the contract tests always cover it.
4. Add exact-case tests for its formula in `tests/unit/pricing/test_rules.py`.

The prompt never mentions rules, and proposals store each line's rule as JSON, so nothing
else changes.

## Consequences

- Rule settings are stored as JSON, so a new setting needs no database migration.
- The contract tests require every rule to return a non-negative `int`, give the same answer
  every time, be immutable, and survive a JSON round trip.
