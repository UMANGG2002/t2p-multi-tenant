"""Line edits: repricing from the line's own copy, all-or-nothing checks, fee table order."""

from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from t2p.domain.extraction import MAX_QUANTITY
from t2p.domain.fee_table import parse_fee_table
from t2p.domain.proposals import (
    InvalidLineEditsError,
    LineEdits,
    LineSource,
    NewLine,
    ProposalLine,
    QuantityChange,
    apply_line_edits,
)
from t2p.domain.proposals.edits import MAX_EDITS

TABLE = parse_fee_table(
    [
        {"code": "RET", "name": "Return", "unit_price": 1_000, "rule": "per_unit"},
        {
            "code": "K1",
            "name": "K-1s",
            "unit_price": 100,
            "rule": "per_unit_after_free",
            "free_units": 2,
        },
        {"code": "BOOK", "name": "Books", "unit_price": 50, "rule": "per_unit"},
    ]
)


def line(code: str, quantity: int) -> ProposalLine:
    row = TABLE.find(code)
    assert row is not None
    position = [r.code for r in TABLE.rows].index(code)
    return ProposalLine.priced(
        row, fee_table_position=position, quantity=quantity, evidence="e", source=LineSource.EXTRACTED
    )


LINES = (line("RET", 1), line("K1", 5))


def errors_of(edits: LineEdits, lines: tuple[ProposalLine, ...] = LINES) -> set[tuple[str, str]]:
    with pytest.raises(InvalidLineEditsError) as raised:
        apply_line_edits(lines, edits, TABLE)
    return {(error.path, error.code) for error in raised.value.errors}


def test_a_quantity_change_is_repriced_from_the_lines_own_rule() -> None:
    k1 = LINES[1]

    result = apply_line_edits(LINES, LineEdits(change=(QuantityChange(k1.id, 3),)), TABLE)

    assert result.lines[1].line_total == 100  # (3 - 2 free) x 100
    assert result.changed == (result.lines[1],)
    assert result.lines[1].id == k1.id


def test_repricing_ignores_the_fee_table_it_is_given() -> None:
    """The pinned table is only for adding services; existing lines keep their copy."""
    cheaper = parse_fee_table(
        [{"code": code, "name": "x", "unit_price": 1, "rule": "per_unit"} for code in ("RET", "K1")]
    )

    result = apply_line_edits(LINES, LineEdits(change=(QuantityChange(LINES[0].id, 2),)), cheaper)

    assert result.lines[0].line_total == 2_000


def test_removing_and_adding_keep_fee_table_order() -> None:
    edits = LineEdits(remove=(LINES[0].id,), add=(NewLine("book", 2), NewLine("RET", 1)))

    result = apply_line_edits(LINES, edits, TABLE)

    assert [(item.code, item.source) for item in result.lines] == [
        ("RET", LineSource.ADDED),
        ("K1", LineSource.EXTRACTED),
        ("BOOK", LineSource.ADDED),
    ]
    assert result.removed == (LINES[0].id,)
    assert [item.line_total for item in result.added] == [100, 1_000]


def test_an_empty_edit_is_refused() -> None:
    assert errors_of(LineEdits()) == {("body", "empty_edit")}


def test_too_many_edits_are_refused() -> None:
    edits = LineEdits(add=tuple(NewLine("BOOK", 1) for _ in range(MAX_EDITS + 1)))

    assert errors_of(edits) == {("body", "too_many_edits")}


@pytest.mark.parametrize("quantity", [0, -1, MAX_QUANTITY + 1, True], ids=str)
def test_out_of_range_quantities_are_refused(quantity: int) -> None:
    edits = LineEdits(
        change=(QuantityChange(LINES[0].id, quantity),), add=(NewLine("BOOK", quantity),)
    )

    assert errors_of(edits) == {
        ("change[0].quantity", "invalid_quantity"),
        ("add[0].quantity", "invalid_quantity"),
    }


def test_every_problem_is_reported_at_once() -> None:
    ret, k1 = LINES
    edits = LineEdits(
        change=(QuantityChange(uuid4(), 1), QuantityChange(ret.id, 2), QuantityChange(ret.id, 3)),
        remove=(uuid4(),),
        add=(NewLine("K1", 1), NewLine("NOPE", 1), NewLine("BOOK", 1), NewLine("book", 1)),
    )

    assert errors_of(edits) == {
        ("change[0].line_id", "unknown_line"),
        ("change[1].line_id", "conflicting_edit"),
        ("change[2].line_id", "conflicting_edit"),
        ("remove[0]", "unknown_line"),
        ("add[0].code", "already_on_proposal"),
        ("add[1].code", "unknown_code"),
        ("add[3].code", "already_on_proposal"),
    }


def test_a_removed_service_can_be_added_back_in_the_same_edit() -> None:
    ret = LINES[0]

    result = apply_line_edits(
        LINES, LineEdits(remove=(ret.id,), add=(NewLine("RET", 4),)), TABLE
    )

    assert [(item.code, item.quantity) for item in result.lines] == [("RET", 4), ("K1", 5)]


@given(
    quantities=st.lists(st.integers(min_value=1, max_value=MAX_QUANTITY), min_size=1, max_size=5)
)
def test_after_any_valid_sequence_of_changes_each_total_matches_its_rule(
    quantities: list[int],
) -> None:
    lines = LINES
    for quantity in quantities:
        lines = apply_line_edits(
            lines, LineEdits(change=(QuantityChange(lines[1].id, quantity),)), TABLE
        ).lines

    assert lines[1].line_total == 100 * max(0, quantities[-1] - 2)
    assert lines[0] == LINES[0]
