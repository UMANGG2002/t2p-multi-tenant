"""Fee tables for firms we have never seen.

1. Any valid table is accepted and survives a round trip.
2. Any valid table with one field broken is rejected with an error, never a crash.
3. Any JSON at all either parses or is rejected with InvalidFeeTableError; nothing else escapes.
"""

import copy
from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st

from t2p.domain.fee_table import (
    FeeTable,
    FieldError,
    InvalidFeeTableError,
    fold_code,
    parse_fee_table,
)
from tests.unit.fee_table.strategies import wire_tables

WireTable = list[dict[str, object]]

# ------------------------------------------------------------------ valid tables


@given(wire_tables())
def test_any_valid_table_is_accepted(wire: WireTable) -> None:
    table = parse_fee_table(wire)

    assert len(table.rows) == len(wire)


@given(wire_tables())
def test_any_valid_table_round_trips_through_its_wire_form(wire: WireTable) -> None:
    table = parse_fee_table(wire)

    assert parse_fee_table(table.to_wire()) == table
    assert parse_fee_table(table.to_wire()).content_hash() == table.content_hash()


@given(wire_tables(min_rows=1))
def test_every_row_can_be_found_by_its_code_in_any_case(wire: WireTable) -> None:
    table = parse_fee_table(wire)

    for row in table.rows:
        assert table.find(row.code) is row
        for variant in (row.code.upper(), row.code.lower(), row.code.swapcase()):
            # upper()/lower() do not always case-fold back to the same letter (Turkish dotless
            # i upper-cases to "I", which folds to "i"), so only same-fold variants must match.
            if fold_code(variant) == fold_code(row.code):
                assert table.find(variant) is row


# ------------------------------------------------------------------ one field broken

Breakage = Callable[[WireTable, int], None]


def _set(field: str, value: object) -> Breakage:
    def apply(rows: WireTable, index: int) -> None:
        rows[index][field] = value

    return apply


def _drop(field: str) -> Breakage:
    def apply(rows: WireTable, index: int) -> None:
        rows[index].pop(field, None)

    return apply


def _duplicate_row(rows: WireTable, index: int) -> None:
    rows.append(copy.deepcopy(rows[index]))


def _misplace_free_units(rows: WireTable, index: int) -> None:
    row = rows[index]
    if row["rule"] == "per_unit_after_free":
        row["free_units"] = -1
    else:
        row["free_units"] = 1


BREAKAGES: dict[str, Breakage] = {
    "code-empty": _set("code", ""),
    "code-padded": _set("code", " PADDED "),
    "code-control-char": _set("code", "A\x00B"),
    "code-number": _set("code", 5),
    "code-missing": _drop("code"),
    "name-empty": _set("name", ""),
    "name-newline": _set("name", "Line\nbreak"),
    "name-missing": _drop("name"),
    "price-string": _set("unit_price", "100"),
    "price-float": _set("unit_price", 1.5),
    "price-whole-float": _set("unit_price", 100.0),
    "price-bool": _set("unit_price", True),
    "price-negative": _set("unit_price", -1),
    "price-too-large": _set("unit_price", 10**12),
    "price-missing": _drop("unit_price"),
    "rule-unknown": _set("rule", "flat"),
    "rule-number": _set("rule", 3),
    "rule-missing": _drop("rule"),
    "free-units-wrong": _misplace_free_units,
    "unknown-field": _set("colour", "red"),
    "hint-number": _set("quantity_hint", 12),
    "duplicate-row": _duplicate_row,
}


@given(
    wire=wire_tables(min_rows=1),
    data=st.data(),
    breakage=st.sampled_from(sorted(BREAKAGES)),
)
def test_breaking_any_one_field_is_rejected_with_an_error(
    wire: WireTable, data: st.DataObject, breakage: str
) -> None:
    index = data.draw(st.integers(0, len(wire) - 1), label="row")
    BREAKAGES[breakage](wire, index)

    with pytest.raises(InvalidFeeTableError) as rejected:
        parse_fee_table(wire)

    assert rejected.value.errors


# ------------------------------------------------------------------ arbitrary input

json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=8),
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=8), children, max_size=4)
    ),
    max_leaves=20,
)

_row_keys = st.sampled_from(
    ["code", "name", "unit_price", "rule", "free_units", "quantity_hint", "other"]
)
row_like = st.dictionaries(_row_keys, json_values, max_size=7)


@given(json_values)
def test_any_json_value_is_parsed_or_rejected_cleanly(body: object) -> None:
    _assert_parses_or_rejects(body)


@given(st.lists(row_like, max_size=6))
def test_any_row_shaped_input_is_parsed_or_rejected_cleanly(body: object) -> None:
    _assert_parses_or_rejects(body)


def _assert_parses_or_rejects(body: object) -> None:
    outcome = _parse_or_collect_errors(body)

    assert isinstance(outcome, FeeTable) or len(outcome) > 0


def _parse_or_collect_errors(body: object) -> FeeTable | tuple[FieldError, ...]:
    try:
        return parse_fee_table(body)
    except InvalidFeeTableError as rejected:
        return rejected.errors
