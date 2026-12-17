"""An advisor's changes to a proposal's lines: change quantities, remove lines, add services.

All changes in one request are checked together and applied all-or-nothing; every problem is
reported at once, with the path of the field at fault (``change[1].quantity``).

A service is added from the fee table version the proposal was priced from, never the current
one, so every line on a proposal comes from the same prices.
"""

from collections import Counter
from dataclasses import dataclass
from typing import Final
from uuid import UUID

from t2p.domain.extraction import MAX_QUANTITY
from t2p.domain.fee_table import FeeTable, FieldError
from t2p.domain.proposals.model import LineSource, ProposalLine

MAX_EDITS: Final = 500


@dataclass(frozen=True)
class QuantityChange:
    line_id: UUID
    quantity: int


@dataclass(frozen=True)
class NewLine:
    code: str
    quantity: int


@dataclass(frozen=True)
class LineEdits:
    change: tuple[QuantityChange, ...] = ()
    remove: tuple[UUID, ...] = ()
    add: tuple[NewLine, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not (self.change or self.remove or self.add)


@dataclass(frozen=True)
class EditedLines:
    lines: tuple[ProposalLine, ...]  # every line after the edit, in fee table order
    changed: tuple[ProposalLine, ...]
    removed: tuple[UUID, ...]
    added: tuple[ProposalLine, ...]


class InvalidLineEditsError(ValueError):
    def __init__(self, errors: list[FieldError]) -> None:
        self.errors = tuple(errors)
        super().__init__(f"{len(errors)} problem(s) with the line edits")


def apply_line_edits(
    lines: tuple[ProposalLine, ...], edits: LineEdits, fee_table: FeeTable
) -> EditedLines:
    """The proposal's lines after ``edits``. ``fee_table`` is the proposal's pinned version.

    Raises ``InvalidLineEditsError`` listing every problem; nothing is applied then.
    """
    errors: list[FieldError] = []
    if edits.is_empty:
        raise InvalidLineEditsError(
            [FieldError("body", "give at least one change, removal or addition", "empty_edit")]
        )
    if len(edits.change) + len(edits.remove) + len(edits.add) > MAX_EDITS:
        raise InvalidLineEditsError(
            [FieldError("body", f"at most {MAX_EDITS} edits per request", "too_many_edits")]
        )

    by_id = {line.id: line for line in lines}
    touched = Counter([change.line_id for change in edits.change] + list(edits.remove))

    changed: list[ProposalLine] = []
    for index, change in enumerate(edits.change):
        path = f"change[{index}]"
        line = _existing_line(by_id, change.line_id, f"{path}.line_id", touched, errors)
        if not _quantity_ok(change.quantity, f"{path}.quantity", errors) or line is None:
            continue
        changed.append(line.with_quantity(change.quantity))

    removed: list[UUID] = []
    for index, line_id in enumerate(edits.remove):
        if _existing_line(by_id, line_id, f"remove[{index}]", touched, errors) is not None:
            removed.append(line_id)

    removed_ids = set(removed)
    kept_codes = {line.code for line in lines if line.id not in removed_ids}
    position = {row.code: index for index, row in enumerate(fee_table.rows)}
    added: list[ProposalLine] = []
    for index, new in enumerate(edits.add):
        path = f"add[{index}]"
        quantity_ok = _quantity_ok(new.quantity, f"{path}.quantity", errors)
        row = fee_table.find(new.code)
        if row is None:
            errors.append(
                FieldError(
                    f"{path}.code",
                    f"{new.code!r} is not in the fee table this proposal was priced from",
                    "unknown_code",
                )
            )
            continue
        if row.code in kept_codes:
            errors.append(
                FieldError(
                    f"{path}.code",
                    f"{row.code!r} is already on the proposal; change its quantity instead",
                    "already_on_proposal",
                )
            )
            continue
        kept_codes.add(row.code)
        if quantity_ok:
            added.append(
                ProposalLine.priced(
                    row,
                    fee_table_position=position[row.code],
                    quantity=new.quantity,
                    evidence=None,
                    source=LineSource.ADDED,
                )
            )

    if errors:
        raise InvalidLineEditsError(errors)

    replaced = {line.id: line for line in changed}
    result = [replaced.get(line.id, line) for line in lines if line.id not in removed_ids]
    result.extend(added)
    result.sort(key=lambda line: line.fee_table_position)
    return EditedLines(
        lines=tuple(result), changed=tuple(changed), removed=tuple(removed), added=tuple(added)
    )


def _existing_line(
    by_id: dict[UUID, ProposalLine],
    line_id: UUID,
    path: str,
    touched: Counter[UUID],
    errors: list[FieldError],
) -> ProposalLine | None:
    line = by_id.get(line_id)
    if line is None:
        errors.append(FieldError(path, "no line with this id on the proposal", "unknown_line"))
        return None
    if touched[line_id] > 1:
        errors.append(
            FieldError(path, "this line is changed or removed more than once", "conflicting_edit")
        )
        return None
    return line


def _quantity_ok(quantity: int, path: str, errors: list[FieldError]) -> bool:
    if type(quantity) is int and 1 <= quantity <= MAX_QUANTITY:
        return True
    errors.append(
        FieldError(
            path,
            f"must be a whole number from 1 to {MAX_QUANTITY}; to drop a line, remove it",
            "invalid_quantity",
        )
    )
    return False
