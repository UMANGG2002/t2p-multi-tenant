"""Reading a fee table in the format from the brief.

The body may be a list of rows or ``{"rows": [...]}``. Each row is flat: rule settings such as
``free_units`` sit next to ``code`` and ``name``. Every problem is reported at once, each with a
path in the firm's own JSON, e.g. ``rows[3].free_units: is required for rule
'per_unit_after_free'``.

Two leniencies, both recorded in docs/decisions/0003-fee-table-validation.md:

- a field whose value is ``null`` counts as absent;
- an empty or blank ``quantity_hint`` counts as absent.

Nothing else is coerced: ``"90000"``, ``90000.0`` and ``true`` are not prices.
"""

from collections.abc import Mapping, Sequence
from typing import Final

from pydantic import ValidationError
from pydantic_core import ErrorDetails

from t2p.domain.fee_table.errors import FieldError, InvalidFeeTableError
from t2p.domain.fee_table.limits import MAX_ERRORS_REPORTED, MAX_ROWS
from t2p.domain.fee_table.model import FeeTable, FeeTableRow, find_table_errors
from t2p.domain.pricing import RULE_NAMES

# Fields that belong to the row itself. Every other key in a row is a setting of its rule.
_ROW_FIELDS: Final = frozenset({"code", "name", "unit_price", "quantity_hint"})

_ALLOWED_RULES: Final = ", ".join(RULE_NAMES)


def parse_fee_table(body: object) -> FeeTable:
    """Validate a fee table from decoded JSON.

    Raises ``InvalidFeeTableError`` listing every problem found.
    """
    raw_rows, errors = _extract_rows(body)
    if raw_rows is None:
        raise InvalidFeeTableError(errors)
    if len(raw_rows) > MAX_ROWS:
        # Refuse oversized input before doing any per-row work.
        raise InvalidFeeTableError(
            [
                FieldError(
                    "rows",
                    f"must have at most {MAX_ROWS} rows, got {len(raw_rows)}",
                    "too_many_rows",
                )
            ]
        )

    parsed: list[tuple[int, FeeTableRow]] = []
    for index, raw_row in enumerate(raw_rows):
        row, row_errors = _parse_row(index, raw_row)
        errors.extend(row_errors)
        if row is not None:
            parsed.append((index, row))

    errors.extend(find_table_errors(parsed))
    if errors:
        raise InvalidFeeTableError(_cap(errors))
    return FeeTable(rows=tuple(row for _, row in parsed))


def _extract_rows(body: object) -> tuple[Sequence[object] | None, list[FieldError]]:
    if isinstance(body, list):
        return body, []

    if not isinstance(body, Mapping):
        return None, [
            FieldError(
                "body", 'must be a list of rows or an object with a "rows" list', "invalid_body"
            )
        ]

    errors = [
        FieldError(str(key), "is not a recognised field", "extra_forbidden")
        for key in body
        if key != "rows"
    ]
    rows = body.get("rows")
    if rows is None:
        errors.append(FieldError("rows", "is required", "missing"))
        return None, errors
    if not isinstance(rows, list):
        errors.append(FieldError("rows", "must be a list", "list_type"))
        return None, errors
    return rows, errors


def _parse_row(index: int, raw_row: object) -> tuple[FeeTableRow | None, list[FieldError]]:
    if not isinstance(raw_row, Mapping):
        return None, [FieldError(f"rows[{index}]", "must be an object", "invalid_row")]

    present = {str(key): value for key, value in raw_row.items() if value is not None}
    row_fields = {key: value for key, value in present.items() if key in _ROW_FIELDS}
    rule_settings = {key: value for key, value in present.items() if key not in _ROW_FIELDS}

    try:
        row = FeeTableRow.model_validate({**row_fields, "pricing": rule_settings})
    except ValidationError as exc:
        rule = rule_settings.get("rule")
        return None, [_field_error(index, error, rule) for error in exc.errors()]
    return row, []


def _field_error(index: int, error: ErrorDetails, rule: object) -> FieldError:
    field = _wire_field(error["loc"])
    return FieldError(f"rows[{index}].{field}", _message(error, field, rule), error["type"])


def _wire_field(loc: tuple[int | str, ...]) -> str:
    """Map a location in the nested row model back to the flat field the firm sent.

    ("code",) -> code
    ("pricing",) -> rule        (the rule itself is missing or unknown)
    ("pricing", "per_unit_after_free", "free_units") -> free_units
    """
    if loc[0] != "pricing":
        return str(loc[0])
    if len(loc) >= 3:
        return str(loc[2])
    return "rule"


def _message(error: ErrorDetails, field: str, rule: object) -> str:
    ctx = error.get("ctx", {})
    match error["type"]:
        case "missing" if field in _ROW_FIELDS:
            return "is required"
        case "missing":
            return f"is required for rule {rule!r}"
        case "extra_forbidden":
            return f"is not a recognised field for rule {rule!r}"
        case "union_tag_not_found":
            return f"is required; one of: {_ALLOWED_RULES}"
        case "union_tag_invalid":
            return f"must be one of: {_ALLOWED_RULES}"
        case "int_type":
            return "must be a whole number (no quotes, no decimals)"
        case "string_type":
            return "must be a string"
        case "greater_than_equal":
            return f"must be at least {ctx['ge']}"
        case "less_than_equal":
            return f"must be at most {ctx['le']}"
        case "string_too_short":
            return "must not be empty"
        case "string_too_long":
            return f"must be at most {ctx['max_length']} characters"
        case "value_error":
            return str(ctx["error"])
        case _:
            return error["msg"]


def _cap(errors: list[FieldError]) -> list[FieldError]:
    if len(errors) <= MAX_ERRORS_REPORTED:
        return errors
    hidden = len(errors) - MAX_ERRORS_REPORTED
    return [
        *errors[:MAX_ERRORS_REPORTED],
        FieldError("rows", f"and {hidden} more error(s) not shown", "too_many_errors"),
    ]
