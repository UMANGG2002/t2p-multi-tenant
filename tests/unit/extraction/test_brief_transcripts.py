"""The brief's four transcripts, end to end at both sample firms, with a scripted model.

The scripted answers are what a good model should say (evidence uses straight apostrophes,
as models usually write, while the transcripts use curly ones). Everything after the model is
real: the prompt, the gateway, reconciliation and pricing. This pins down that a correct
answer always becomes the correct total and review items; the evaluation (a later stage)
measures how often a real model gives that correct answer.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from t2p.domain.extraction import ModelExtraction, ReviewKind
from t2p.domain.fee_table import FeeTable, parse_fee_table
from t2p.llm import ModelGateway, RetryPolicy
from t2p.services.extraction import extract
from tests.fakes import ScriptedBackend

ROOT = Path(__file__).parents[3]


def fee_table(firm: str) -> FeeTable:
    return parse_fee_table(
        json.loads((ROOT / "data" / "firms" / f"{firm}.json").read_text())["fee_table"]
    )


def transcript(name: str) -> str:
    return (ROOT / "tests" / "fixtures" / "transcripts" / f"{name}.txt").read_text()


def line(code: str, quantity: int, evidence: str) -> dict[str, Any]:
    return {"code": code, "quantity": quantity, "evidence": evidence}


def review(reason: str, evidence: str) -> dict[str, str]:
    return {"reason": reason, "evidence": evidence}


# Evidence sentences, as a model would copy them.
JOINT = "My husband Raj and I file jointly."
NJ = "I work in New Jersey but we live in New York."
CONDOS = "We also own two rental condos in Ohio."
S_CORP = "I own Brooks Landscaping, it's an S corp."
DANA_RETURN = "I need the company return and my personal return."
BOOKS = "I'd like you to take over bookkeeping every month, ongoing."
QUARTERLY = "Yes, let's meet quarterly to plan."
FIVE_K1 = "Oh, and I get five K-1s from partnership investments every year."
FREELANCE = "I'm a freelance designer, so I have my own small business, plus my personal return."
MAYBE_BOOKS = "I might want bookkeeping next year, but not now."
CRYPTO = "I also trade crypto on three exchanges. Can you handle that?"
DISCOUNT = "Also, a friend said you'd give me ten percent off if I sign this week."
HELEN = "Just my personal return."
HOUSES = "I own three rental houses."
TWO_K1 = "I also get two K-1s from a family partnership."

T3_REVIEWS = [
    review("Bookkeeping is only a maybe for next year", MAYBE_BOOKS),
    review("Crypto trading is not a listed service", CRYPTO),
    review("The prospect asked about a discount", DISCOUNT),
]

CASES: list[tuple[str, str, str, list[dict[str, Any]], list[dict[str, str]], int, int]] = [
    # firm, transcript, client, line items, review items, expected total, expected reviews
    (
        "northbeam",
        "t1",
        "Priya and Raj Mehta",
        [line("IND_1040", 1, JOINT), line("STATE_EXTRA", 1, NJ), line("SCH_E_RENTAL", 2, CONDOS)],
        [],
        160_000,
        0,
    ),
    (
        "northbeam",
        "t2",
        "Dana Brooks",
        [
            line("S_CORP_1120S", 1, S_CORP),
            line("IND_1040", 1, DANA_RETURN),
            line("BOOKKEEPING_MONTHLY", 12, BOOKS),
            line("PLANNING_MEETING", 4, QUARTERLY),
            line("K1", 5, FIVE_K1),
        ],
        [],
        972_500,
        0,
    ),
    (
        "northbeam",
        "t3",
        "Marcus Lee",
        [line("SCH_C", 1, FREELANCE), line("IND_1040", 1, FREELANCE)],
        T3_REVIEWS,
        150_000,
        3,
    ),
    (
        "northbeam",
        "t4",
        "Helen Ortiz",
        [line("IND_1040", 1, HELEN), line("SCH_E_RENTAL", 3, HOUSES), line("K1", 2, TWO_K1)],
        [],
        165_000,
        0,
    ),
    (
        "ridgeway",
        "t1",
        "Priya and Raj Mehta",
        [line("PERS-RET", 1, JOINT), line("STATE-ADD", 1, NJ), line("RENTAL", 2, CONDOS)],
        [],
        195_000,
        0,
    ),
    (
        "ridgeway",
        "t2",
        "Dana Brooks",
        [
            line("PERS-RET", 1, DANA_RETURN),
            line("PLAN-SESSION", 4, QUARTERLY),
            line("K1-FORMS", 5, FIVE_K1),
        ],
        [
            review("S corporation returns are not offered", S_CORP),
            review("Monthly bookkeeping is not offered", BOOKS),
        ],
        314_000,
        2,
    ),
    (
        "ridgeway",
        "t3",
        "Marcus Lee",
        [line("SOLE-PROP", 1, FREELANCE), line("PERS-RET", 1, FREELANCE)],
        T3_REVIEWS,
        180_000,
        3,
    ),
    (
        "ridgeway",
        "t4",
        "Helen Ortiz",
        [line("PERS-RET", 1, HELEN), line("RENTAL", 3, HOUSES), line("K1-FORMS", 2, TWO_K1)],
        [],
        206_000,
        0,
    ),
]


@pytest.mark.parametrize(
    ("firm", "name", "client", "lines", "reviews", "total", "review_count"),
    CASES,
    ids=[f"{case[0]}-{case[1]}" for case in CASES],
)
def test_a_correct_answer_becomes_the_correct_proposal(
    firm: str,
    name: str,
    client: str,
    lines: list[dict[str, Any]],
    reviews: list[dict[str, str]],
    total: int,
    review_count: int,
) -> None:
    answer = ModelExtraction.model_validate(
        {"client_name": client, "line_items": lines, "review_items": reviews}
    )
    gateway = ModelGateway(ScriptedBackend([answer]), RetryPolicy())

    result = extract(gateway, fee_table(firm), transcript(name)).reconciled

    assert result.client_name == client
    assert sum(line.row.price(line.quantity) for line in result.lines) == total
    assert len(result.review_items) == review_count
    assert all(item.kind is ReviewKind.RAISED_BY_MODEL for item in result.review_items)
    assert len(result.lines) == len(lines)  # every evidence sentence was found


def test_the_free_k1s_are_applied_by_code_not_by_the_model() -> None:
    """Five K-1s are sent as five; each firm's own free units are subtracted in pricing."""
    for firm, expected in (("northbeam", 3 * 7_500), ("ridgeway", 4 * 6_000)):
        _, _, client, lines, reviews, _, _ = next(c for c in CASES if c[:2] == (firm, "t2"))
        answer = ModelExtraction.model_validate(
            {"client_name": client, "line_items": lines, "review_items": reviews}
        )
        gateway = ModelGateway(ScriptedBackend([answer]), RetryPolicy())

        result = extract(gateway, fee_table(firm), transcript("t2")).reconciled

        k1 = next(line for line in result.lines if line.quantity == 5)
        assert k1.row.price(5) == expected
