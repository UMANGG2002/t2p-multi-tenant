# 0011: Reporting

**Status:** accepted

`GET /reports/summary` returns, for the calling firm only: proposal count by status, total
quoted value per month, and the share of proposals that needed review.

- **All in SQL.** Three aggregate statements; no proposal or line row is loaded into Python.
  The share is computed in SQL too.
- **Money from stored line totals.** Each line total was computed by code (`price_line`)
  when its quantity was set, so the report agrees with every proposal's own total and the
  pricing rules are never repeated in SQL. A later fee table change does not move past months.
- **"Needed review"** means the proposal had at least one review item when it came out of
  extraction, even if all were resolved since. Counting only open items would make the share
  fall as advisors do their job, which is not what the question asks.
- **Months** are calendar months in UTC, from the first proposal to the latest, with empty
  months included as zeros so a chart has no misleading gaps.
- **Isolation** is row-level security plus an explicit `firm_id` in each query. A test checks
  three firms' reports against each other.
- **Every status appears**, at 0 if the firm has none, so clients never guess.
