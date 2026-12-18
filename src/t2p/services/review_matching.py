"""Deciding whether an expected review item was actually raised, with the model.

A review item is free text: the model writes its own reason and quotes its own evidence. The
expected side is a short label ("crypto", "unoffered:s_corp_return"). Substring matching on
keywords — what the CLI harness does — is cheap and perfectly reproducible, but it calls a
paraphrase a miss and an incidental word a hit. Here the model reads both sides and says which
expected items were actually covered.

One call per case covers every expected review at once, not one call each.
"""

from dataclasses import dataclass
from typing import Final

from pydantic import BaseModel, Field

from t2p.llm import ModelCallError, ModelGateway, StructuredCall


@dataclass(frozen=True)
class RaisedReview:
    reason: str
    evidence: str


@dataclass(frozen=True)
class ReviewMatch:
    about: str
    raised: bool
    covered_by: int | None  # index into the raised list
    why: str


class _Match(BaseModel):
    about: str
    raised: bool
    covered_by: int | None = Field(
        default=None, description="Index of the raised item that covers it, or null."
    )
    why: str = Field(max_length=300)


class _Matches(BaseModel):
    matches: list[_Match]


_INSTRUCTIONS: Final = """\
A proposal from a sales call has review items on it: things a person must decide rather than
price automatically. You are given what a reviewer expected to be flagged, and what was
actually flagged.

For each expected item, say whether anything actually flagged covers it — the same concern in
different words counts, a merely similar word does not. Give the index of the item that covers
it, and one short sentence why. An expected item nothing addresses is simply not raised; do not
stretch to find a match.
"""


def match_reviews(
    gateway: ModelGateway, expected: list[str], raised: list[RaisedReview]
) -> list[ReviewMatch]:
    """Raises ``ModelCallError``. An empty ``expected`` needs no call at all."""
    if not expected:
        return []
    if not raised:
        return [
            ReviewMatch(about=about, raised=False, covered_by=None, why="nothing was flagged")
            for about in expected
        ]

    expected_block = "\n".join(f"- {about}" for about in expected)
    raised_block = "\n".join(
        f"[{index}] reason: {item.reason}\n    evidence: {item.evidence}"
        for index, item in enumerate(raised)
    )
    result = gateway.call(
        StructuredCall(
            instructions=_INSTRUCTIONS,
            user_content=(
                f"<expected>\n{expected_block}\n</expected>\n\n"
                f"<actually_flagged>\n{raised_block}\n</actually_flagged>"
            ),
            output_type=_Matches,
        )
    )
    return _validated(result.output, expected, len(raised))


def _validated(matches: _Matches, expected: list[str], raised_count: int) -> list[ReviewMatch]:
    """One result per expected item, in the order asked, with indexes that really exist."""
    by_about = {match.about: match for match in matches.matches}
    out: list[ReviewMatch] = []
    for about in expected:
        match = by_about.get(about)
        if match is None:
            out.append(ReviewMatch(about, False, None, "the matcher did not answer for this item"))
            continue
        covered_by = match.covered_by
        if covered_by is not None and not (0 <= covered_by < raised_count):
            covered_by = None
        out.append(
            ReviewMatch(
                about=about,
                raised=bool(match.raised and (covered_by is not None or raised_count > 0)),
                covered_by=covered_by,
                why=match.why,
            )
        )
    return out


def match_or_unknown(
    gateway: ModelGateway, expected: list[str], raised: list[RaisedReview]
) -> tuple[list[ReviewMatch], str | None]:
    """Never let a model outage sink a whole run: report the failure beside the case."""
    try:
        return match_reviews(gateway, expected, raised), None
    except ModelCallError as error:
        return (
            [ReviewMatch(about, False, None, f"matcher failed: {error}") for about in expected],
            str(error),
        )
