"""Proposal status, line repricing, money formatting and the transcript fingerprint."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from t2p.domain.extraction import transcript_fingerprint
from t2p.domain.fee_table import parse_fee_table
from t2p.domain.money import format_cents
from t2p.domain.pricing import PricingError
from t2p.domain.proposals import (
    LineSource,
    ProposalLine,
    ProposalReviewItem,
    ProposalStatus,
    status_for,
)

ROW = parse_fee_table(
    [
        {
            "code": "K1",
            "name": "K-1s",
            "unit_price": 7_500,
            "rule": "per_unit_after_free",
            "free_units": 2,
        }
    ]
).rows[0]


def review_item(*, resolved: bool) -> ProposalReviewItem:
    return ProposalReviewItem(
        id=uuid4(),
        position=0,
        kind="raised_by_model",
        reason="r",
        evidence="",
        resolution_note="n" if resolved else None,
        resolved_at=datetime.now(UTC) if resolved else None,
    )


@pytest.mark.parametrize(
    ("resolved", "status"),
    [
        ([], ProposalStatus.DRAFT),
        ([True], ProposalStatus.DRAFT),
        ([False], ProposalStatus.NEEDS_REVIEW),
        ([True, False], ProposalStatus.NEEDS_REVIEW),
    ],
)
def test_status_follows_open_review_items(resolved: list[bool], status: ProposalStatus) -> None:
    assert status_for(review_item(resolved=r) for r in resolved) is status


def test_a_line_copies_the_fee_table_row_and_prices_it() -> None:
    line = ProposalLine.priced(
        ROW, fee_table_position=4, quantity=5, evidence="five K-1s", source=LineSource.EXTRACTED
    )

    assert (line.code, line.name, line.unit_price, line.pricing) == (
        ROW.code,
        ROW.name,
        ROW.unit_price,
        ROW.pricing,
    )
    assert line.line_total == 3 * 7_500
    assert line.pricing_note == "first 2 free"


@pytest.mark.parametrize(("quantity", "total"), [(1, 0), (2, 0), (3, 7_500), (10, 60_000)])
def test_with_quantity_reprices_including_the_free_unit_edges(quantity: int, total: int) -> None:
    line = ProposalLine.priced(
        ROW, fee_table_position=0, quantity=5, evidence=None, source=LineSource.ADDED
    )

    assert line.with_quantity(quantity).line_total == total


def test_with_quantity_refuses_what_pricing_refuses() -> None:
    line = ProposalLine.priced(
        ROW, fee_table_position=0, quantity=1, evidence=None, source=LineSource.ADDED
    )

    with pytest.raises(PricingError):
        line.with_quantity(0)


@pytest.mark.parametrize(
    ("cents", "text"),
    [(0, "$0.00"), (5, "$0.05"), (100, "$1.00"), (123_456, "$1,234.56"), (-250, "-$2.50")],
)
def test_format_cents(cents: int, text: str) -> None:
    assert format_cents(cents) == text


def test_format_cents_refuses_floats() -> None:
    with pytest.raises(TypeError):
        format_cents(1.5)  # type: ignore[arg-type]


@given(st.integers(min_value=0, max_value=10**12))
def test_format_cents_round_trips(cents: int) -> None:
    text = format_cents(cents)
    assert int(text.lstrip("$").replace(",", "").replace(".", "")) == cents


BASE = "Advisor: Hi.\nPat: I'd like my return done.\n"


@pytest.mark.parametrize(
    "copy",
    [
        BASE.replace("\n", "\r\n"),
        "\ufeff" + BASE,
        BASE.replace("I'd", "I\u2019d"),
        "  " + BASE.replace(" ", "  ") + "\n\n",
        BASE.replace("\n", " "),
    ],
    ids=["crlf", "bom", "curly-quote", "extra-spaces", "joined-lines"],
)
def test_copies_of_the_same_call_have_the_same_fingerprint(copy: str) -> None:
    assert transcript_fingerprint(copy) == transcript_fingerprint(BASE)


@pytest.mark.parametrize(
    "different",
    [BASE.replace("Pat", "pat"), BASE.replace("return", "returns"), BASE + "Pat: Bye."],
    ids=["letter-case", "word", "extra-sentence"],
)
def test_any_change_to_the_words_changes_the_fingerprint(different: str) -> None:
    assert transcript_fingerprint(different) != transcript_fingerprint(BASE)


def test_the_fingerprint_is_a_sha256_hex_digest() -> None:
    assert len(transcript_fingerprint(BASE)) == 64
    assert transcript_fingerprint(BASE) == transcript_fingerprint(BASE)
