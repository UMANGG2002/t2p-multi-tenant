"""Hypothesis strategies that generate fee tables for firms we have never seen.

Codes and names use any printable Unicode (hyphens, spaces inside, accents, non-Latin
scripts), prices span the full allowed range, and rules come from RULE_STRATEGIES, so a new
rule type is automatically part of these tables.
"""

from hypothesis import strategies as st

from t2p.domain.fee_table import fold_code
from t2p.domain.fee_table.limits import (
    MAX_CODE_LENGTH,
    MAX_HINT_LENGTH,
    MAX_NAME_LENGTH,
    MAX_UNIT_PRICE_CENTS,
)
from tests.strategies import any_rule


def _no_edge_whitespace(text: str) -> bool:
    return text == text.strip()


# Codes: no control or invisible characters at all.
_code_chars = st.characters(codec="utf-8", exclude_categories=["Cc", "Cf", "Cs", "Co", "Cn"])
# Names and hints: anything except control characters.
_text_chars = st.characters(codec="utf-8", exclude_categories=["Cc", "Cs"])


def _text(chars: st.SearchStrategy[str], max_length: int) -> st.SearchStrategy[str]:
    """Mostly short strings (fast to generate), sometimes exactly at the length limit."""
    short = st.text(chars, min_size=1, max_size=24)
    at_limit = st.text(chars, min_size=max_length, max_size=max_length)
    return (short | at_limit).filter(_no_edge_whitespace).filter(str.strip)


codes = _text(_code_chars, MAX_CODE_LENGTH)
names = _text(_text_chars, MAX_NAME_LENGTH)
hints = st.none() | _text(_text_chars, MAX_HINT_LENGTH)
unit_prices = st.integers(min_value=0, max_value=MAX_UNIT_PRICE_CENTS)


@st.composite
def wire_rows(draw: st.DrawFn) -> dict[str, object]:
    """One valid row in the brief's flat format."""
    row: dict[str, object] = {
        "code": draw(codes),
        "name": draw(names),
        "unit_price": draw(unit_prices),
        **draw(any_rule).model_dump(),
    }
    hint = draw(hints)
    if hint is not None:
        row["quantity_hint"] = hint
    return row


def wire_tables(
    min_rows: int = 0, max_rows: int = 15
) -> st.SearchStrategy[list[dict[str, object]]]:
    """A valid fee table: rows whose codes differ even when letter case is ignored."""
    return st.lists(
        wire_rows(),
        min_size=min_rows,
        max_size=max_rows,
        unique_by=lambda row: fold_code(str(row["code"])),
    )
