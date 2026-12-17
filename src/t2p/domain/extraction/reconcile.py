"""Turning the model's answer into proposal lines and review items, trusting none of it.

Every line item must pass all of these, or it becomes a review item instead:

- its code is in this firm's fee table (exact match, or the same code ignoring letter case);
- its quantity is a whole number from 1 to MAX_QUANTITY;
- its evidence is really in the transcript (see ``grounding``);
- no other line item names the same service (two lines for one service means the model is
  unsure how to count, for example two returns for a couple filing jointly).

The model's own review items are kept. If nothing at all was found, that is a review item too:
a blank proposal never goes out silently. Nothing here prices anything.
"""

from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from t2p.domain.extraction.grounding import is_grounded
from t2p.domain.extraction.schema import ExtractedLineItem, ModelExtraction
from t2p.domain.fee_table import FeeTable, FeeTableRow

MAX_QUANTITY: Final = 1_000


class ReviewKind(StrEnum):
    RAISED_BY_MODEL = "raised_by_model"
    UNKNOWN_CODE = "unknown_code"
    INVALID_QUANTITY = "invalid_quantity"
    UNGROUNDED_EVIDENCE = "ungrounded_evidence"
    DUPLICATE_SERVICE = "duplicate_service"
    NOTHING_FOUND = "nothing_found"
    MISSING_CLIENT_NAME = "missing_client_name"


@dataclass(frozen=True)
class ProposedLine:
    row: FeeTableRow  # the fee table row, with its price and rule, this line will be priced from
    quantity: int
    evidence: str


@dataclass(frozen=True)
class ReviewItem:
    kind: ReviewKind
    reason: str
    evidence: str

    @property
    def raised_by_model(self) -> bool:
        return self.kind is ReviewKind.RAISED_BY_MODEL


@dataclass(frozen=True)
class Reconciled:
    client_name: str | None
    lines: tuple[ProposedLine, ...]
    review_items: tuple[ReviewItem, ...]

    @property
    def needs_review(self) -> bool:
        return bool(self.review_items)


def reconcile(extraction: ModelExtraction, fee_table: FeeTable, transcript: str) -> Reconciled:
    review: list[ReviewItem] = []
    accepted: dict[str, list[tuple[ExtractedLineItem, FeeTableRow]]] = defaultdict(list)

    for item in extraction.line_items:
        problem = _problem_with(item, fee_table, transcript)
        if problem is not None:
            review.append(problem)
            continue
        row = fee_table.find(item.code)
        assert row is not None  # checked by _problem_with
        accepted[row.code].append((item, row))

    lines: list[ProposedLine] = []
    for code, items in accepted.items():
        if len(items) > 1:
            review.append(
                ReviewItem(
                    ReviewKind.DUPLICATE_SERVICE,
                    f"The service {code!r} was listed {len(items)} times "
                    f"(quantities {', '.join(str(item.quantity) for item, _ in items)}); "
                    "decide how many are needed",
                    " | ".join(item.evidence for item, _ in items),
                )
            )
            continue
        item, row = items[0]
        lines.append(ProposedLine(row=row, quantity=item.quantity, evidence=item.evidence))

    review.extend(
        ReviewItem(ReviewKind.RAISED_BY_MODEL, item.reason, item.evidence)
        for item in extraction.review_items
    )

    client_name = extraction.client_name.strip() or None
    if client_name is None:
        review.append(
            ReviewItem(ReviewKind.MISSING_CLIENT_NAME, "No client name was found in the call", "")
        )
    if not lines and not review:
        review.append(
            ReviewItem(
                ReviewKind.NOTHING_FOUND,
                "No services or questions were found in the call; check the transcript",
                "",
            )
        )

    position = {row.code: index for index, row in enumerate(fee_table.rows)}
    lines.sort(key=lambda line: position[line.row.code])  # the firm's own order
    return Reconciled(client_name=client_name, lines=tuple(lines), review_items=tuple(review))


def _problem_with(
    item: ExtractedLineItem, fee_table: FeeTable, transcript: str
) -> ReviewItem | None:
    row = fee_table.find(item.code)
    if row is None:
        return ReviewItem(
            ReviewKind.UNKNOWN_CODE,
            f"The model suggested {item.code!r}, which is not in this firm's fee table",
            item.evidence,
        )
    if not 1 <= item.quantity <= MAX_QUANTITY:
        return ReviewItem(
            ReviewKind.INVALID_QUANTITY,
            f"Quantity {item.quantity} for {row.code!r} is outside 1 to {MAX_QUANTITY}",
            item.evidence,
        )
    if not is_grounded(item.evidence, transcript):
        return ReviewItem(
            ReviewKind.UNGROUNDED_EVIDENCE,
            f"The evidence for {row.code!r} could not be found in the transcript",
            item.evidence,
        )
    return None
