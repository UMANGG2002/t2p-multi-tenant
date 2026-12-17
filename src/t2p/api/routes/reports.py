"""Reports: what a firm has quoted, computed in the database for the calling firm only."""

from datetime import date

from fastapi import APIRouter
from pydantic import BaseModel, Field

from t2p.api.dependencies import CallingFirm, EngineDep
from t2p.services import reports as service

router = APIRouter(tags=["reports"])


class MonthResponse(BaseModel):
    month: str = Field(description="Calendar month in UTC, as YYYY-MM.", examples=["2026-11"])
    proposal_count: int
    quoted_value: int = Field(description="US cents: the sum of that month's proposal totals.")


class SummaryReport(BaseModel):
    count_by_status: dict[str, int] = Field(description="Every status, including those at 0.")
    total_proposals: int
    needed_review: int = Field(
        description="Proposals that had at least one review item, even if since resolved."
    )
    needed_review_share: float | None = Field(
        description="needed_review / total_proposals, 0 to 1; null with no proposals."
    )
    total_quoted_value: int = Field(description="US cents, across every proposal.")
    by_month: list[MonthResponse] = Field(
        description="Every month from the first proposal to the latest, including empty ones."
    )


def _month(value: date) -> str:
    return f"{value.year:04d}-{value.month:02d}"


@router.get(
    "/reports/summary",
    summary="Proposal counts, quoted value per month, and how many needed review",
    description=(
        "For the calling firm only. Computed in SQL from the stored line totals, so it always "
        "agrees with each proposal's own total."
    ),
)
def summary(firm_id: CallingFirm, engine: EngineDep) -> SummaryReport:
    report = service.summary(engine, firm_id)
    return SummaryReport(
        count_by_status=report.count_by_status,
        total_proposals=report.total_proposals,
        needed_review=report.needed_review,
        needed_review_share=report.needed_review_share,
        total_quoted_value=report.total_quoted_value,
        by_month=[
            MonthResponse(
                month=_month(month.month),
                proposal_count=month.proposal_count,
                quoted_value=month.quoted_value,
            )
            for month in report.months
        ],
    )
