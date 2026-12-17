"""FeeTable and FeeTableRow behaviour: lookup, cross-row rules, wire form and content hash."""

import pytest

from t2p.domain.fee_table import (
    FeeTable,
    FeeTableRow,
    FieldError,
    InvalidFeeTableError,
    find_table_errors,
    fold_code,
)
from t2p.domain.fee_table.limits import MAX_ROWS
from t2p.domain.pricing import PerUnit, PerUnitAfterFree


def make_row(code: str = "IND", unit_price: int = 100, **overrides: object) -> FeeTableRow:
    fields: dict[str, object] = {
        "code": code,
        "name": "Individual return",
        "unit_price": unit_price,
        "pricing": PerUnit(),
        **overrides,
    }
    return FeeTableRow.model_validate(fields)


# ------------------------------------------------------------------ rows


def test_row_prices_through_its_rule() -> None:
    row = make_row(code="K1", unit_price=7_500, pricing=PerUnitAfterFree(free_units=2))

    assert row.price(5) == 22_500


def test_row_wire_form_is_flat_and_in_the_brief_field_order() -> None:
    row = make_row(
        code="K1",
        unit_price=7_500,
        pricing=PerUnitAfterFree(free_units=2),
        quantity_hint="Total number of K-1s received",
    )

    assert list(row.to_wire().items()) == [
        ("code", "K1"),
        ("name", "Individual return"),
        ("unit_price", 7_500),
        ("rule", "per_unit_after_free"),
        ("free_units", 2),
        ("quantity_hint", "Total number of K-1s received"),
    ]


def test_row_wire_form_omits_an_absent_hint() -> None:
    assert "quantity_hint" not in make_row().to_wire()


# ------------------------------------------------------------------ codes


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("K1", "k1"),
        ("PERS-RET", "pers-ret"),
        ("e\u0301", "\u00e9"),  # é written as two characters vs one
        ("STRASSE", "straße"),
    ],
)
def test_fold_code_treats_case_and_unicode_form_as_the_same_code(left: str, right: str) -> None:
    assert fold_code(left) == fold_code(right)


def test_find_prefers_an_exact_match_then_ignores_case() -> None:
    table = FeeTable(rows=(make_row("K1"), make_row("IND_1040")))

    assert table.find("K1") is table.rows[0]
    assert table.find("k1") is table.rows[0]
    assert table.find("ind_1040") is table.rows[1]
    assert table.find("K2") is None


DOTLESS_I = "\u0131"  # Turkish dotless i


def test_dotless_i_is_a_different_letter_from_capital_i() -> None:
    """Found by Hypothesis: dotless i upper-cases to "I", but the two fold to different keys."""
    table = FeeTable(rows=(make_row(DOTLESS_I), make_row("i")))

    assert table.find(DOTLESS_I) is table.rows[0]
    assert table.find("I") is table.rows[1]


# ------------------------------------------------------------------ cross-row rules


def test_duplicate_code_is_rejected_at_the_later_row() -> None:
    with pytest.raises(InvalidFeeTableError) as caught:
        FeeTable(rows=(make_row("K1"), make_row("IND"), make_row("K1")))

    assert caught.value.errors == (
        FieldError("rows[2].code", "duplicates the code in rows[0]", "duplicate_code"),
    )


def test_codes_differing_only_by_case_are_rejected() -> None:
    with pytest.raises(InvalidFeeTableError) as caught:
        FeeTable(rows=(make_row("K1"), make_row("k1")))

    (error,) = caught.value.errors
    assert error.path == "rows[1].code"
    assert error.code == "duplicate_code_ignoring_case"
    assert "'K1' in rows[0]" in error.message


def test_errors_keep_the_original_row_positions() -> None:
    """The parser passes only the rows that validated, with their original indexes."""
    errors = find_table_errors([(3, make_row("A")), (9, make_row("A"))])

    assert [error.path for error in errors] == ["rows[9].code"]


def test_too_many_rows_is_rejected() -> None:
    rows = tuple(make_row(f"C{i}") for i in range(MAX_ROWS + 1))

    with pytest.raises(InvalidFeeTableError) as caught:
        FeeTable(rows=rows)

    assert caught.value.errors[0].code == "too_many_rows"


def test_empty_table_is_valid_and_reports_itself_empty() -> None:
    assert FeeTable(rows=()).is_empty
    assert not FeeTable(rows=(make_row(),)).is_empty


def test_fee_table_invalid_requires_at_least_one_error() -> None:
    with pytest.raises(ValueError, match="at least one FieldError"):
        InvalidFeeTableError([])


def test_fee_table_invalid_message_names_the_first_problem() -> None:
    error = InvalidFeeTableError([FieldError("rows[0].code", "is required", "missing")])

    assert "rows[0].code: is required" in str(error)


# ------------------------------------------------------------------ content hash


def test_same_content_gives_the_same_hash() -> None:
    assert (
        FeeTable(rows=(make_row(),)).content_hash() == FeeTable(rows=(make_row(),)).content_hash()
    )


def test_a_one_cent_price_change_changes_the_hash() -> None:
    before = FeeTable(rows=(make_row(unit_price=100),))
    after = FeeTable(rows=(make_row(unit_price=101),))

    assert before.content_hash() != after.content_hash()


def test_row_order_changes_the_hash() -> None:
    forward = FeeTable(rows=(make_row("A"), make_row("B")))
    reversed_ = FeeTable(rows=(make_row("B"), make_row("A")))

    assert forward.content_hash() != reversed_.content_hash()


def test_hash_is_hex_sha256() -> None:
    digest = FeeTable(rows=()).content_hash()

    assert len(digest) == 64
    assert int(digest, 16) >= 0
