"""Reconciliation: every reason a model's line item becomes a review item instead."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from t2p.domain.extraction import MAX_QUANTITY, ModelExtraction, ReviewKind, reconcile
from t2p.domain.fee_table import FeeTable, parse_fee_table

TRANSCRIPT = (
    "Advisor: What do you need?\n"
    "Prospect: My personal return, and I own two rental houses.\n"
    "Prospect: Could you also do my crypto?"
)
TABLE = parse_fee_table(
    [
        {"code": "RET", "name": "Personal return", "unit_price": 100, "rule": "per_unit"},
        {"code": "RENT", "name": "Rental property", "unit_price": 50, "rule": "per_unit"},
    ]
)
RETURN = {"code": "RET", "quantity": 1, "evidence": "My personal return"}
RENTALS = {"code": "RENT", "quantity": 2, "evidence": "I own two rental houses."}


def answer(
    *line_items: dict[str, object],
    reviews: list[dict[str, str]] | None = None,
    client: str = "Pat Prospect",
) -> ModelExtraction:
    return ModelExtraction.model_validate(
        {"client_name": client, "line_items": list(line_items), "review_items": reviews or []}
    )


def test_a_clean_answer_becomes_lines_with_nothing_to_review() -> None:
    result = reconcile(answer(RETURN, RENTALS), TABLE, TRANSCRIPT)

    assert [(line.row.code, line.quantity) for line in result.lines] == [("RET", 1), ("RENT", 2)]
    assert result.review_items == ()
    assert not result.needs_review
    assert result.client_name == "Pat Prospect"


def test_lines_follow_the_firms_own_order() -> None:
    result = reconcile(answer(RENTALS, RETURN), TABLE, TRANSCRIPT)

    assert [line.row.code for line in result.lines] == ["RET", "RENT"]


def test_a_code_differing_only_in_letter_case_is_matched() -> None:
    result = reconcile(answer({**RETURN, "code": "ret"}), TABLE, TRANSCRIPT)

    assert [line.row.code for line in result.lines] == ["RET"]


def test_a_code_not_in_the_fee_table_becomes_a_review_item() -> None:
    crypto = {"code": "CRYPTO", "quantity": 1, "evidence": "Could you also do my crypto?"}

    result = reconcile(answer(RETURN, crypto), TABLE, TRANSCRIPT)

    assert [line.row.code for line in result.lines] == ["RET"]
    (item,) = result.review_items
    assert item.kind is ReviewKind.UNKNOWN_CODE
    assert "'CRYPTO'" in item.reason
    assert item.evidence == "Could you also do my crypto?"


@pytest.mark.parametrize("quantity", [0, -1, MAX_QUANTITY + 1])
def test_an_impossible_quantity_becomes_a_review_item(quantity: int) -> None:
    result = reconcile(answer({**RENTALS, "quantity": quantity}), TABLE, TRANSCRIPT)

    assert result.lines == ()
    assert [item.kind for item in result.review_items] == [ReviewKind.INVALID_QUANTITY]


def test_evidence_not_in_the_transcript_becomes_a_review_item() -> None:
    invented = {**RENTALS, "quantity": 3, "evidence": "I own three rental houses."}

    result = reconcile(answer(RETURN, invented), TABLE, TRANSCRIPT)

    assert [line.row.code for line in result.lines] == ["RET"]
    assert [item.kind for item in result.review_items] == [ReviewKind.UNGROUNDED_EVIDENCE]


def test_the_same_service_listed_twice_goes_to_review_instead_of_being_added_up() -> None:
    """Two returns for a couple filing jointly is the classic case: a person decides."""
    twice = {**RETURN, "code": "ret", "evidence": "Advisor: What do you need?"}

    result = reconcile(answer(RETURN, twice, RENTALS), TABLE, TRANSCRIPT)

    assert [line.row.code for line in result.lines] == ["RENT"]
    (item,) = result.review_items
    assert item.kind is ReviewKind.DUPLICATE_SERVICE
    assert "2 times" in item.reason


def test_the_models_own_review_items_are_kept() -> None:
    review = {"reason": "Crypto is not offered", "evidence": "Could you also do my crypto?"}

    result = reconcile(answer(RETURN, reviews=[review]), TABLE, TRANSCRIPT)

    (item,) = result.review_items
    assert item.kind is ReviewKind.RAISED_BY_MODEL
    assert item.raised_by_model
    assert (item.reason, item.evidence) == (review["reason"], review["evidence"])


def test_a_missing_client_name_is_flagged() -> None:
    result = reconcile(answer(RETURN, client="   "), TABLE, TRANSCRIPT)

    assert result.client_name is None
    assert [item.kind for item in result.review_items] == [ReviewKind.MISSING_CLIENT_NAME]


def test_an_empty_answer_never_passes_silently() -> None:
    result = reconcile(answer(), TABLE, TRANSCRIPT)

    assert result.lines == ()
    assert [item.kind for item in result.review_items] == [ReviewKind.NOTHING_FOUND]
    assert result.needs_review


def test_another_firms_codes_are_never_priced() -> None:
    """A model answering with a code from some other firm's table gets a review item."""
    sample = Path(__file__).parents[3] / "data" / "firms" / "northbeam.json"
    other_firm: FeeTable = parse_fee_table(json.loads(sample.read_text())["fee_table"])
    foreign = {"code": other_firm.rows[0].code, "quantity": 1, "evidence": "My personal return"}

    result = reconcile(answer(foreign), TABLE, TRANSCRIPT)

    assert result.lines == ()
    assert [item.kind for item in result.review_items] == [ReviewKind.UNKNOWN_CODE]


@pytest.mark.parametrize(
    "bad_answer",
    [
        {
            "client_name": "x",
            "line_items": [{"code": "RET", "quantity": 1.5, "evidence": "e"}],
            "review_items": [],
        },
        {"client_name": "x", "line_items": [{"code": "RET", "evidence": "e"}], "review_items": []},
        {"client_name": "x", "line_items": [], "review_items": [], "total": 100},
        {"line_items": [], "review_items": []},
    ],
    ids=["fractional-quantity", "missing-quantity", "extra-field", "missing-client-name"],
)
def test_answers_in_the_wrong_shape_are_rejected_before_use(bad_answer: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ModelExtraction.model_validate(bad_answer)
