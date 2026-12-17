"""Errors that point at the exact field at fault, so a firm can fix every problem in one go."""

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FieldError:
    """One problem with one field.

    path:    where the problem is, in the firm's own JSON, e.g. ``rows[3].free_units``
    message: what is wrong, in plain words
    code:    stable machine-readable kind, e.g. ``missing`` or ``duplicate_code``
    """

    path: str
    message: str
    code: str


class InvalidFeeTableError(ValueError):
    """A fee table failed validation. ``errors`` lists every problem found, never just the first."""

    def __init__(self, errors: Sequence[FieldError]) -> None:
        if not errors:
            raise ValueError("InvalidFeeTableError needs at least one FieldError")
        self.errors: tuple[FieldError, ...] = tuple(errors)
        first = self.errors[0]
        super().__init__(
            f"fee table is invalid ({len(self.errors)} error(s)); "
            f"first: {first.path}: {first.message}"
        )
