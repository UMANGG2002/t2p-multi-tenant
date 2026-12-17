"""A proposal: priced lines, review items, and the status that follows from them.

Every line carries its own copy of the code, name, unit price and rule it was priced with. A
line is repriced only from that copy (``with_quantity``), never from the firm's current fee
table, so changing prices later cannot change an existing proposal.

The proposal total is the sum of its line totals, computed here and nowhere else. The API
response and the rendered document both read it from the same ``Proposal``, so they cannot
disagree.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from t2p.domain.fee_table import FeeTableRow
from t2p.domain.pricing import PricingRule, price_line


class ProposalStatus(StrEnum):
    DRAFT = "draft"  # nothing left for a person to decide
    NEEDS_REVIEW = "needs_review"  # at least one review item is still open
    SENT = "sent"  # out for signature with the signing provider
    SIGNED = "signed"  # the client signed
    DECLINED = "declined"  # the client declined

    @property
    def is_open_for_editing(self) -> bool:
        """Lines and reviews may change only before a proposal is sent."""
        return self in (ProposalStatus.DRAFT, ProposalStatus.NEEDS_REVIEW)


class LineSource(StrEnum):
    EXTRACTED = "extracted"  # found in the transcript
    ADDED = "added"  # added by an advisor while editing


@dataclass(frozen=True)
class ProposalLine:
    id: UUID
    fee_table_position: int  # the service's place in the pinned fee table: the display order
    code: str
    name: str
    unit_price: int  # cents, copied from the fee table when the line was made
    pricing: PricingRule  # copied likewise
    quantity: int
    line_total: int  # cents, always price_line(pricing, unit_price, quantity)
    evidence: str | None  # the transcript sentence behind an extracted line
    source: LineSource

    @classmethod
    def priced(
        cls,
        row: FeeTableRow,
        *,
        fee_table_position: int,
        quantity: int,
        evidence: str | None,
        source: LineSource,
    ) -> "ProposalLine":
        """A new line for ``row``, copying its price and rule and pricing ``quantity``."""
        return cls(
            id=uuid4(),
            fee_table_position=fee_table_position,
            code=row.code,
            name=row.name,
            unit_price=row.unit_price,
            pricing=row.pricing,
            quantity=quantity,
            line_total=row.price(quantity),
            evidence=evidence,
            source=source,
        )

    def with_quantity(self, quantity: int) -> "ProposalLine":
        """This line for a new quantity, repriced from the line's own copy of price and rule."""
        return replace(
            self,
            quantity=quantity,
            line_total=price_line(self.pricing, unit_price=self.unit_price, quantity=quantity),
        )

    @property
    def pricing_note(self) -> str:
        return self.pricing.describe()


@dataclass(frozen=True)
class ProposalReviewItem:
    id: UUID
    position: int
    kind: str  # a ReviewKind value; stored as text so new kinds need no migration
    reason: str
    evidence: str
    resolution_note: str | None = None
    resolved_at: datetime | None = None

    @property
    def is_open(self) -> bool:
        return self.resolved_at is None


def status_for(review_items: Iterable[ProposalReviewItem]) -> ProposalStatus:
    """``needs_review`` while any review item is open, otherwise ``draft``."""
    if any(item.is_open for item in review_items):
        return ProposalStatus.NEEDS_REVIEW
    return ProposalStatus.DRAFT


@dataclass(frozen=True)
class Proposal:
    id: UUID
    status: ProposalStatus
    client_name: str | None
    transcript: str
    fee_table_version_id: UUID
    fee_table_version: int
    lines: tuple[ProposalLine, ...]
    review_items: tuple[ProposalReviewItem, ...]
    revision: int
    created_at: datetime
    updated_at: datetime
    extraction: dict[str, Any] = field(default_factory=dict[str, Any])

    @property
    def total(self) -> int:
        """Cents. The only place a proposal's total is added up."""
        return sum(line.line_total for line in self.lines)

    @property
    def open_review_items(self) -> tuple[ProposalReviewItem, ...]:
        return tuple(item for item in self.review_items if item.is_open)

    def review_item(self, item_id: UUID) -> ProposalReviewItem | None:
        return next((item for item in self.review_items if item.id == item_id), None)
