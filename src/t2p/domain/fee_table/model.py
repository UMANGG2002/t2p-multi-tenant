"""What a valid fee table is, independent of HTTP or storage.

A ``FeeTableRow`` holds one service: its code, name, unit price, optional quantity hint and
its pricing rule. A ``FeeTable`` holds the rows and the rules that span them (unique codes,
row limit). Both are immutable: a fee table change always produces a new ``FeeTable``.

Principle: we never alter what a firm sends. A value is accepted exactly as given or rejected
with a reason. The only equivalences are ``null`` and empty ``quantity_hint`` meaning "absent"
(see docs/decisions/0003-fee-table-validation.md).
"""

import hashlib
import json
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictInt,
    StringConstraints,
)

from t2p.domain.fee_table.errors import FieldError, InvalidFeeTableError
from t2p.domain.fee_table.limits import (
    MAX_CODE_LENGTH,
    MAX_HINT_LENGTH,
    MAX_NAME_LENGTH,
    MAX_ROWS,
    MAX_UNIT_PRICE_CENTS,
)
from t2p.domain.pricing import PricingRule, price_line


def fold_code(code: str) -> str:
    """Comparison key for codes: Unicode-normalised (NFC) and case-folded.

    Two codes with the same key count as the same code. Tables may not contain both, so a model
    answer of ``k1`` can only ever match one row.
    """
    return unicodedata.normalize("NFC", code).casefold()


def _check_code(value: str) -> str:
    if value != value.strip():
        raise ValueError("must not start or end with whitespace")
    # Category "C*" covers control characters and invisible ones such as zero-width spaces,
    # which would make two codes look identical while comparing different.
    if any(unicodedata.category(char).startswith("C") for char in value):
        raise ValueError("must not contain control or invisible characters")
    return value


def _check_display_text(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    if value != value.strip():
        raise ValueError("must not start or end with whitespace")
    if any(unicodedata.category(char) == "Cc" for char in value):
        raise ValueError("must not contain control characters such as tabs or newlines")
    return value


def _blank_means_absent(value: object) -> object:
    if isinstance(value, str) and not value.strip():
        return None
    return value


Code = Annotated[
    str,
    StringConstraints(min_length=1, max_length=MAX_CODE_LENGTH),
    AfterValidator(_check_code),
]
Name = Annotated[
    str,
    StringConstraints(min_length=1, max_length=MAX_NAME_LENGTH),
    AfterValidator(_check_display_text),
]
QuantityHint = Annotated[
    str,
    StringConstraints(max_length=MAX_HINT_LENGTH),
    AfterValidator(_check_display_text),
]
UnitPriceCents = Annotated[StrictInt, Field(ge=0, le=MAX_UNIT_PRICE_CENTS)]


class FeeTableRow(BaseModel):
    """One service a firm offers. Rule settings live inside ``pricing``."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    code: Code
    name: Name
    unit_price: UnitPriceCents
    pricing: PricingRule
    quantity_hint: Annotated[QuantityHint | None, BeforeValidator(_blank_means_absent)] = None

    def price(self, quantity: int) -> int:
        """Line total in cents for ``quantity`` units of this service."""
        return price_line(self.pricing, unit_price=self.unit_price, quantity=quantity)

    def to_wire(self) -> dict[str, object]:
        """The flat format from the brief: rule settings sit next to the other fields."""
        wire: dict[str, object] = {
            "code": self.code,
            "name": self.name,
            "unit_price": self.unit_price,
            **self.pricing.model_dump(),
        }
        if self.quantity_hint is not None:
            wire["quantity_hint"] = self.quantity_hint
        return wire


def find_table_errors(indexed_rows: Iterable[tuple[int, FeeTableRow]]) -> list[FieldError]:
    """Problems that span rows: the row limit and duplicate codes.

    Rows come with their position in the firm's original list, so a message can say
    ``rows[7].code`` even when earlier rows failed validation and were left out.
    """
    rows = list(indexed_rows)
    errors: list[FieldError] = []

    if len(rows) > MAX_ROWS:
        errors.append(
            FieldError(
                "rows", f"must have at most {MAX_ROWS} rows, got {len(rows)}", "too_many_rows"
            )
        )

    first_seen: dict[str, int] = {}
    first_seen_folded: dict[str, tuple[int, str]] = {}
    for index, row in rows:
        folded = fold_code(row.code)
        if row.code in first_seen:
            errors.append(
                FieldError(
                    f"rows[{index}].code",
                    f"duplicates the code in rows[{first_seen[row.code]}]",
                    "duplicate_code",
                )
            )
        elif folded in first_seen_folded:
            other_index, other_code = first_seen_folded[folded]
            errors.append(
                FieldError(
                    f"rows[{index}].code",
                    f"matches {other_code!r} in rows[{other_index}] when letter case is ignored",
                    "duplicate_code_ignoring_case",
                )
            )
        else:
            first_seen[row.code] = index
            first_seen_folded[folded] = (index, row.code)
    return errors


@dataclass(frozen=True)
class FeeTable:
    """A firm's whole fee table. Construction fails if the cross-row rules are broken."""

    rows: tuple[FeeTableRow, ...]

    def __post_init__(self) -> None:
        errors = find_table_errors(enumerate(self.rows))
        if errors:
            raise InvalidFeeTableError(errors)

    @property
    def is_empty(self) -> bool:
        return not self.rows

    def find(self, code: str) -> FeeTableRow | None:
        """The row for ``code``: an exact match first, otherwise a match ignoring letter case.

        The table rules guarantee there is at most one case-insensitive match.
        """
        exact = self._rows_by_code.get(code)
        if exact is not None:
            return exact
        return self._rows_by_folded_code.get(fold_code(code))

    def to_wire(self) -> list[dict[str, object]]:
        return [row.to_wire() for row in self.rows]

    def content_hash(self) -> str:
        """SHA-256 of the table's canonical JSON.

        Key order inside a row does not matter; row order does, because the firm's order is used
        in the prompt and on rendered proposals.
        """
        canonical = json.dumps(
            self.to_wire(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @cached_property
    def _rows_by_code(self) -> dict[str, FeeTableRow]:
        return {row.code: row for row in self.rows}

    @cached_property
    def _rows_by_folded_code(self) -> dict[str, FeeTableRow]:
        return {fold_code(row.code): row for row in self.rows}
