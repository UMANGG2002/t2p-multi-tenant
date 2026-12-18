"""Rendering: the document's total is the proposal's total, and nothing from a call is markup."""

import html
import re
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st

from t2p.domain.fee_table import parse_fee_table
from t2p.domain.money import format_cents
from t2p.domain.proposals import (
    LineSource,
    Proposal,
    ProposalDocument,
    ProposalLine,
    ProposalReviewItem,
    ProposalStatus,
    markdown_text,
    render_html,
    render_markdown,
)

TABLE = parse_fee_table(
    [
        {"code": "RET", "name": "Return", "unit_price": 90_000, "rule": "per_unit"},
        {
            "code": "K1",
            "name": "K-1s",
            "unit_price": 7_500,
            "rule": "per_unit_after_free",
            "free_units": 2,
        },
    ]
)
NOW = datetime(2026, 12, 17, 10, 30, tzinfo=UTC)


def proposal(
    *,
    quantities: tuple[int, ...] = (1, 5),
    client_name: str | None = "Pat Doe",
    review_items: tuple[ProposalReviewItem, ...] = (),
) -> Proposal:
    lines = tuple(
        ProposalLine.priced(
            row, fee_table_position=i, quantity=q, evidence=None, source=LineSource.EXTRACTED
        )
        for i, (row, q) in enumerate(zip(TABLE.rows, quantities, strict=False))
    )
    return Proposal(
        id=uuid4(),
        status=ProposalStatus.NEEDS_REVIEW
        if any(item.is_open for item in review_items)
        else ProposalStatus.DRAFT,
        client_name=client_name,
        transcript="t",
        fee_table_version_id=uuid4(),
        fee_table_version=3,
        lines=lines,
        review_items=review_items,
        revision=1,
        created_at=NOW,
        updated_at=NOW,
    )


def item(reason: str, *, evidence: str = "", note: str | None = None) -> ProposalReviewItem:
    return ProposalReviewItem(
        id=uuid4(),
        position=0,
        kind="raised_by_model",
        reason=reason,
        evidence=evidence,
        resolution_note=note,
        resolved_at=NOW if note else None,
    )


def test_markdown_has_the_header_lines_and_total() -> None:
    p = proposal()
    text = render_markdown(ProposalDocument("Northwind", p))

    assert text.splitlines()[:5] == [
        "# Proposal for Pat Doe",
        "",
        "**Prepared by:** Northwind  ",
        "**Date:** December 17, 2026  ",
        f"**Reference:** P-{p.id.hex[:8].upper()}",
    ]
    assert "| K-1s | 5 | $75.00 | first 2 free | $225.00 |" in text
    assert "| **Total** | | | | **$1,125.00** |" in text
    assert "## Acceptance" in text


def test_the_document_is_for_the_client_and_leaves_review_and_internals_out() -> None:
    document = ProposalDocument(
        "F",
        proposal(
            review_items=(
                item("Asked for a discount", evidence="Ten percent off?"),
                item("Crypto", note="Quoted separately"),
            )
        ),
    )

    for text in (render_markdown(document), render_html(document)):
        for internal in (
            "Needs review", "Review notes", "Asked for a discount", "Ten percent off?",
            "Quoted separately", "fee table version", "Status",
        ):  # fmt: skip
            assert internal not in text
        assert text.index("Services") < text.index("Acceptance")


def test_the_reference_is_stable_and_short() -> None:
    p = proposal()

    reference = ProposalDocument("F", p).reference

    assert reference == f"P-{p.id.hex[:8].upper()}"
    assert reference in render_markdown(ProposalDocument("F", p))
    assert reference in render_html(ProposalDocument("F", p))


def test_a_missing_client_name_is_said_plainly() -> None:
    text = render_markdown(ProposalDocument("F", proposal(client_name=None)))

    assert text.startswith("# Proposal for Client name not found")


def test_a_proposal_without_lines_shows_a_zero_total() -> None:
    empty = proposal(quantities=())

    assert "**Total:** $0.00" in render_markdown(ProposalDocument("F", empty))
    assert "$0.00" in render_html(ProposalDocument("F", empty))


@pytest.mark.parametrize(
    "hostile",
    [
        "<img src=x onerror=alert(1)>",
        "[click](https://evil.example)",
        "![x](https://evil.example/a.png)",
        "**bold** _it_ `code` ~~gone~~",
        "a | b | c",
        "line one\n# heading\n- item",
        "Tom & Jerry &amp; co",
        "\\*escaped\\*",
    ],
)
def test_markdown_text_cannot_produce_markup(hostile: str) -> None:
    escaped = markdown_text(hostile)

    assert "\n" not in escaped
    assert "<" not in escaped
    assert re.search(r"(?<!\\)[\[\]|*_`~#]", escaped) is None
    assert re.search(r"&(?!amp;|lt;)", escaped) is None


@given(st.text(max_size=200))
def test_html_contains_call_text_only_escaped(value: str) -> None:
    document = ProposalDocument(
        value, proposal(client_name=value or None, review_items=(item(value or "x", evidence=value),))
    )

    rendered = render_html(document)

    if value:
        assert html.escape(value, quote=True) in rendered
    stripped = rendered
    for safe in ("<!DOCTYPE html>",):
        stripped = stripped.replace(safe, "")
    tags = set(re.findall(r"<\s*/?\s*([a-zA-Z][\w-]*)", stripped))
    assert tags <= {
        "html", "head", "meta", "title", "style", "body", "main", "header", "footer", "div",
        "h1", "h2", "dl", "dt", "dd", "section", "strong", "span", "table", "thead", "tbody",
        "tfoot", "tr", "th", "td", "p",
    }  # fmt: skip


@given(quantities=st.tuples(st.integers(1, 1_000), st.integers(1, 1_000)))
def test_both_formats_show_exactly_the_proposals_total(quantities: tuple[int, int]) -> None:
    p = proposal(quantities=quantities)
    document = ProposalDocument("F", p)
    total = format_cents(p.total)

    assert f"**{total}**" in render_markdown(document)
    assert f"<td class=num>{total}</td></tr></tfoot>" in render_html(document)
    assert p.total == 90_000 * quantities[0] + 7_500 * max(0, quantities[1] - 2)
