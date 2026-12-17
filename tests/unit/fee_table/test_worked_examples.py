"""The four transcripts from the brief, priced against both sample firms.

Expected services and quantities are read straight from the transcripts:

T1  Priya and Raj Mehta: one joint return, one extra state (work in NJ, live in NY),
    two rental condos.
T2  Dana Brooks: S corporation return, personal return, monthly bookkeeping (12),
    quarterly planning (4), five K-1s received.
T3  Marcus Lee: sole proprietor business and personal return. The "maybe" bookkeeping,
    crypto and the discount request are review items, not priced lines.
T4  Helen Ortiz: personal return, three rental houses, two K-1s. Texas only, so no extra state.

Services a firm does not offer (Ridgeway has no S corporation return or bookkeeping) become
review items, so they are absent here. These totals are what the whole pipeline must produce.
"""

import json
from pathlib import Path

import pytest

from t2p.domain.fee_table import FeeTable, parse_fee_table

FIRMS_DIR = Path(__file__).parents[3] / "data" / "firms"

CASES = [
    # firm, transcript, {code: quantity}, expected total in cents
    ("northbeam", "T1", {"IND_1040": 1, "STATE_EXTRA": 1, "SCH_E_RENTAL": 2}, 160_000),
    (
        "northbeam",
        "T2",
        {
            "S_CORP_1120S": 1,
            "IND_1040": 1,
            "BOOKKEEPING_MONTHLY": 12,
            "PLANNING_MEETING": 4,
            "K1": 5,
        },
        972_500,
    ),
    ("northbeam", "T3", {"SCH_C": 1, "IND_1040": 1}, 150_000),
    ("northbeam", "T4", {"IND_1040": 1, "SCH_E_RENTAL": 3, "K1": 2}, 165_000),
    ("ridgeway", "T1", {"PERS-RET": 1, "STATE-ADD": 1, "RENTAL": 2}, 195_000),
    ("ridgeway", "T2", {"PERS-RET": 1, "PLAN-SESSION": 4, "K1-FORMS": 5}, 314_000),
    ("ridgeway", "T3", {"SOLE-PROP": 1, "PERS-RET": 1}, 180_000),
    ("ridgeway", "T4", {"PERS-RET": 1, "RENTAL": 3, "K1-FORMS": 2}, 206_000),
]


def load_fee_table(firm: str) -> FeeTable:
    firm_file = FIRMS_DIR / f"{firm}.json"
    return parse_fee_table(json.loads(firm_file.read_text())["fee_table"])


@pytest.mark.parametrize(
    ("firm", "lines", "expected_total"),
    [pytest.param(firm, lines, total, id=f"{firm}-{t}") for firm, t, lines, total in CASES],
)
def test_transcript_total_for_each_sample_firm(
    firm: str, lines: dict[str, int], expected_total: int
) -> None:
    table = load_fee_table(firm)

    total = 0
    for code, quantity in lines.items():
        row = table.find(code)
        assert row is not None, f"{code} missing from {firm}"
        total += row.price(quantity)

    assert total == expected_total


def test_k1_free_units_differ_by_firm() -> None:
    """The same five K-1s cost differently because each firm sets its own free units."""
    northbeam_k1 = load_fee_table("northbeam").find("K1")
    ridgeway_k1 = load_fee_table("ridgeway").find("K1-FORMS")
    assert northbeam_k1 is not None
    assert ridgeway_k1 is not None

    assert northbeam_k1.price(5) == 3 * 7_500
    assert ridgeway_k1.price(5) == 4 * 6_000
