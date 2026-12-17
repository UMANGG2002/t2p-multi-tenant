"""The firm summary report, computed entirely in the database.

One statement per figure, each an aggregate: no proposal or line row is ever loaded into
Python. Row-level security limits every one to the calling firm, and each also names
``firm_id`` explicitly.

Money is summed from the stored line totals (``proposal_lines.line_total``), which code
computed when each quantity was set. So the report agrees with every proposal's own total by
construction, and the pricing rules never need repeating in SQL.

Months are calendar months in UTC (the database session's time zone is forced to UTC).
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import text

from t2p.db import TenantTx


@dataclass(frozen=True)
class MonthTotal:
    month: date  # the first day of the month
    proposal_count: int
    quoted_value: int  # cents


@dataclass(frozen=True)
class Summary:
    count_by_status: dict[str, int]
    total_proposals: int
    needed_review: int  # proposals that had at least one review item, resolved or not
    needed_review_share: float | None  # 0..1, None when there are no proposals
    months: list[MonthTotal]
    total_quoted_value: int  # cents


# Every status appears, with 0 when a firm has none, so a client never has to guess.
_COUNT_BY_STATUS = text(
    """
    SELECT s.status, count(p.id) AS proposals
    FROM unnest(CAST(:statuses AS text[])) AS s(status)
    LEFT JOIN proposals p ON p.status = s.status AND p.firm_id = :firm_id
    GROUP BY s.status
    """
)

# "Needed review" is about how the proposal came out of extraction, not where it is now:
# a proposal whose review items have all been resolved still needed review.
_TOTALS = text(
    """
    WITH flagged AS (
        SELECT p.id,
               EXISTS (SELECT 1 FROM review_items r WHERE r.proposal_id = p.id) AS needed_review
        FROM proposals p
        WHERE p.firm_id = :firm_id
    )
    SELECT count(*) AS total,
           count(*) FILTER (WHERE needed_review) AS needed_review,
           round(count(*) FILTER (WHERE needed_review)::numeric / nullif(count(*), 0), 4)
               AS share,
           coalesce((SELECT sum(l.line_total) FROM proposal_lines l
                     WHERE l.firm_id = :firm_id), 0) AS value
    FROM flagged
    """
)

# Every month from the firm's first proposal to its last, including months with none, so a
# chart drawn from it has no misleading gaps.
_BY_MONTH = text(
    """
    WITH per_proposal AS (
        SELECT p.id,
               date_trunc('month', p.created_at)::date AS month,
               coalesce((SELECT sum(l.line_total) FROM proposal_lines l
                         WHERE l.proposal_id = p.id), 0) AS value
        FROM proposals p
        WHERE p.firm_id = :firm_id
    ),
    span AS (
        SELECT generate_series(min(month), max(month), interval '1 month')::date AS month
        FROM per_proposal
        HAVING count(*) > 0
    )
    SELECT span.month,
           count(per_proposal.id) AS proposals,
           coalesce(sum(per_proposal.value), 0) AS value
    FROM span
    LEFT JOIN per_proposal ON per_proposal.month = span.month
    GROUP BY span.month
    ORDER BY span.month
    """
)


def summary(tx: TenantTx, statuses: list[str]) -> Summary:
    params = {"firm_id": tx.firm_id}
    by_status = {
        row.status: row.proposals
        for row in tx.connection.execute(_COUNT_BY_STATUS, {**params, "statuses": statuses})
    }
    totals = tx.connection.execute(_TOTALS, params).one()
    months = [
        MonthTotal(month=row.month, proposal_count=row.proposals, quoted_value=int(row.value))
        for row in tx.connection.execute(_BY_MONTH, params)
    ]
    return Summary(
        count_by_status={status: by_status.get(status, 0) for status in statuses},
        total_proposals=totals.total,
        needed_review=totals.needed_review,
        needed_review_share=float(totals.share) if totals.share is not None else None,
        months=months,
        total_quoted_value=int(totals.value),
    )
