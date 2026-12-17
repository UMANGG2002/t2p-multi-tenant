"""Reading fee tables in the brief's JSON format: what is accepted, and every way to be rejected."""

import json
from pathlib import Path

import pytest

from t2p.domain.fee_table import FieldError, InvalidFeeTableError, parse_fee_table
from t2p.domain.fee_table.limits import MAX_ERRORS_REPORTED, MAX_ROWS
from t2p.domain.pricing import PerUnit, PerUnitAfterFree

FIRMS_DIR = Path(__file__).parents[3] / "data" / "firms"
SAMPLE_FIRMS = sorted(FIRMS_DIR.glob("*.json"))


def valid_row(**overrides: object) -> dict[str, object]:
    return {
        "code": "IND_1040",
        "name": "Individual return",
        "unit_price": 90_000,
        "rule": "per_unit",
        "quantity_hint": "Per return",
        **overrides,
    }


def errors_for(body: object) -> list[tuple[str, str]]:
    with pytest.raises(InvalidFeeTableError) as caught:
        parse_fee_table(body)
    return [(error.path, error.code) for error in caught.value.errors]


# ------------------------------------------------------------------ accepted


def test_sample_firm_files_exist() -> None:
    assert [path.name for path in SAMPLE_FIRMS] == ["northbeam.json", "ridgeway.json"]


@pytest.mark.parametrize("firm_file", SAMPLE_FIRMS, ids=lambda path: path.stem)
def test_sample_firms_parse_and_round_trip_unchanged(firm_file: Path) -> None:
    wire = json.loads(firm_file.read_text())["fee_table"]

    table = parse_fee_table(wire)

    assert table.to_wire() == wire


def test_rows_may_be_wrapped_in_an_object() -> None:
    assert parse_fee_table({"rows": [valid_row()]}) == parse_fee_table([valid_row()])


def test_empty_table_is_accepted() -> None:
    assert parse_fee_table([]).is_empty


def test_after_free_row_carries_its_setting() -> None:
    table = parse_fee_table([valid_row(code="K1", rule="per_unit_after_free", free_units=2)])

    assert table.rows[0].pricing == PerUnitAfterFree(free_units=2)


def test_null_rule_setting_counts_as_absent() -> None:
    """Spreadsheet exports often carry an empty free_units column on every row."""
    table = parse_fee_table([valid_row(free_units=None)])

    assert table.rows[0].pricing == PerUnit()


@pytest.mark.parametrize("hint", [None, "", "   "], ids=["null", "empty", "blank"])
def test_null_or_blank_hint_counts_as_absent(hint: object) -> None:
    table = parse_fee_table([valid_row(quantity_hint=hint)])

    assert table.rows[0].quantity_hint is None


def test_codes_may_contain_hyphens_spaces_and_non_latin_letters() -> None:
    rows = [valid_row(code=code) for code in ["PERS-RET", "K1 FORMS", "Déclaration", "申告"]]

    assert [row.code for row in parse_fee_table(rows).rows] == [
        "PERS-RET",
        "K1 FORMS",
        "Déclaration",
        "申告",
    ]


def test_key_order_inside_a_row_does_not_change_the_hash() -> None:
    row = valid_row()
    shuffled = dict(reversed(list(row.items())))

    assert parse_fee_table([row]).content_hash() == parse_fee_table([shuffled]).content_hash()


# ------------------------------------------------------------------ rejected: one problem each


@pytest.mark.parametrize(
    ("row", "path", "code"),
    [
        # code
        pytest.param(valid_row(code=None), "rows[0].code", "missing", id="code-null"),
        pytest.param(valid_row(code=""), "rows[0].code", "string_too_short", id="code-empty"),
        pytest.param(valid_row(code=" K1"), "rows[0].code", "value_error", id="code-padded"),
        pytest.param(valid_row(code="K\u200b1"), "rows[0].code", "value_error", id="code-zwsp"),
        pytest.param(valid_row(code="K\n1"), "rows[0].code", "value_error", id="code-newline"),
        pytest.param(valid_row(code=101), "rows[0].code", "string_type", id="code-number"),
        pytest.param(valid_row(code="X" * 65), "rows[0].code", "string_too_long", id="code-long"),
        # name
        pytest.param(valid_row(name=""), "rows[0].name", "string_too_short", id="name-empty"),
        pytest.param(valid_row(name="  "), "rows[0].name", "value_error", id="name-blank"),
        pytest.param(valid_row(name="Tax\treturn"), "rows[0].name", "value_error", id="name-tab"),
        pytest.param(valid_row(name="Return "), "rows[0].name", "value_error", id="name-padded"),
        pytest.param(valid_row(name=5), "rows[0].name", "string_type", id="name-number"),
        # unit_price
        pytest.param(valid_row(unit_price=None), "rows[0].unit_price", "missing", id="price-null"),
        pytest.param(
            valid_row(unit_price="90000"), "rows[0].unit_price", "int_type", id="price-str"
        ),
        pytest.param(
            valid_row(unit_price=900.5), "rows[0].unit_price", "int_type", id="price-frac"
        ),
        pytest.param(valid_row(unit_price=90000.0), "rows[0].unit_price", "int_type", id="price-f"),
        pytest.param(valid_row(unit_price=True), "rows[0].unit_price", "int_type", id="price-bool"),
        pytest.param(
            valid_row(unit_price=-1), "rows[0].unit_price", "greater_than_equal", id="price-neg"
        ),
        pytest.param(
            valid_row(unit_price=10**10 + 1), "rows[0].unit_price", "less_than_equal", id="too-big"
        ),
        # rule and its settings
        pytest.param(valid_row(rule=None), "rows[0].rule", "union_tag_not_found", id="rule-null"),
        pytest.param(
            valid_row(rule="flat"), "rows[0].rule", "union_tag_invalid", id="rule-unknown"
        ),
        pytest.param(valid_row(rule=1), "rows[0].rule", "union_tag_invalid", id="rule-number"),
        pytest.param(
            valid_row(rule="per_unit_after_free"),
            "rows[0].free_units",
            "missing",
            id="free-missing",
        ),
        pytest.param(
            valid_row(rule="per_unit_after_free", free_units=-1),
            "rows[0].free_units",
            "greater_than_equal",
            id="free-negative",
        ),
        pytest.param(
            valid_row(rule="per_unit_after_free", free_units="2"),
            "rows[0].free_units",
            "int_type",
            id="free-string",
        ),
        pytest.param(
            valid_row(free_units=0), "rows[0].free_units", "extra_forbidden", id="free-on-per_unit"
        ),
        # quantity_hint and unknown fields
        pytest.param(
            valid_row(quantity_hint="x" * 301),
            "rows[0].quantity_hint",
            "string_too_long",
            id="hint",
        ),
        pytest.param(
            valid_row(quantity_hint=12), "rows[0].quantity_hint", "string_type", id="hint-number"
        ),
        pytest.param(valid_row(colour="red"), "rows[0].colour", "extra_forbidden", id="unknown"),
    ],
)
def test_each_invalid_field_is_reported_at_its_path(
    row: dict[str, object], path: str, code: str
) -> None:
    assert errors_for([row]) == [(path, code)]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(5, [("body", "invalid_body")], id="number"),
        pytest.param("rows", [("body", "invalid_body")], id="string"),
        pytest.param(None, [("body", "invalid_body")], id="null"),
        pytest.param({}, [("rows", "missing")], id="object-without-rows"),
        pytest.param({"rows": "x"}, [("rows", "list_type")], id="rows-not-a-list"),
        pytest.param(["IND"], [("rows[0]", "invalid_row")], id="row-not-an-object"),
        pytest.param(
            {"rows": [], "version": 2}, [("version", "extra_forbidden")], id="unknown-top-field"
        ),
    ],
)
def test_wrong_body_shapes_are_rejected(body: object, expected: list[tuple[str, str]]) -> None:
    assert errors_for(body) == expected


# ------------------------------------------------------------------ messages


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (valid_row(rule="per_unit_after_free"), "is required for rule 'per_unit_after_free'"),
        (valid_row(free_units=1), "is not a recognised field for rule 'per_unit'"),
        (valid_row(rule="flat"), "must be one of: per_unit, per_unit_after_free"),
        (valid_row(rule=None), "is required; one of: per_unit, per_unit_after_free"),
        (valid_row(unit_price="1"), "must be a whole number (no quotes, no decimals)"),
        (valid_row(unit_price=-5), "must be at least 0"),
        (valid_row(unit_price=10**11), "must be at most 10000000000"),
        (valid_row(code=None), "is required"),
        (valid_row(code=""), "must not be empty"),
        (valid_row(code=" X"), "must not start or end with whitespace"),
        (valid_row(name=7), "must be a string"),
        (valid_row(quantity_hint="h" * 301), "must be at most 300 characters"),
    ],
)
def test_messages_are_plain_words(row: dict[str, object], message: str) -> None:
    with pytest.raises(InvalidFeeTableError) as caught:
        parse_fee_table([row])

    assert [error.message for error in caught.value.errors] == [message]


def test_rare_error_kinds_fall_back_to_pydantic_wording() -> None:
    """JSON can carry a lone UTF-16 surrogate such as "\\ud800", which is not a valid string."""
    body = json.loads('[{"code": "\\ud800", "name": "n", "unit_price": 1, "rule": "per_unit"}]')

    with pytest.raises(InvalidFeeTableError) as caught:
        parse_fee_table(body)

    (error,) = caught.value.errors
    assert (error.path, error.code) == ("rows[0].code", "string_unicode")
    assert "unicode" in error.message


# ------------------------------------------------------------------ many problems at once


def test_every_problem_is_reported_in_one_response() -> None:
    rows = [
        valid_row(code="A", unit_price="100"),
        valid_row(code="B", rule="per_unit_after_free"),
        valid_row(code="C", colour="blue"),
        valid_row(code="a"),
    ]

    assert errors_for({"rows": rows}) == [
        ("rows[0].unit_price", "int_type"),
        ("rows[1].free_units", "missing"),
        ("rows[2].colour", "extra_forbidden"),
    ]


def test_duplicates_are_found_among_rows_that_passed_validation() -> None:
    rows = [valid_row(code="K1"), valid_row(code="X", unit_price=-1), valid_row(code="k1")]

    assert errors_for(rows) == [
        ("rows[1].unit_price", "greater_than_equal"),
        ("rows[2].code", "duplicate_code_ignoring_case"),
    ]


def test_too_many_rows_is_refused_before_reading_them() -> None:
    """Every row here is invalid; only the count is reported, so none of them was validated."""
    rows = [valid_row(code=f"C{i}", unit_price=-1) for i in range(MAX_ROWS + 1)]

    assert errors_for(rows) == [("rows", "too_many_rows")]


def test_error_list_is_capped_with_a_summary() -> None:
    rows = [valid_row(code=f"C{i}", unit_price=-1) for i in range(MAX_ERRORS_REPORTED + 5)]

    with pytest.raises(InvalidFeeTableError) as caught:
        parse_fee_table(rows)

    errors = caught.value.errors
    assert len(errors) == MAX_ERRORS_REPORTED + 1
    assert errors[-1] == FieldError("rows", "and 5 more error(s) not shown", "too_many_errors")
