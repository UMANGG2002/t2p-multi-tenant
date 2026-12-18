"""Loading the golden set and expressing a case against one firm's fee table.

A golden case is written in service keys (``individual_return``), with no firm's codes or
prices. For a given firm it becomes concrete: each expected service maps to that firm's code,
its line total is what that firm's price and rule give, and the expected proposal total is
their sum. A service the firm does not offer cannot be a priced line, so it becomes an
expected review item instead (the "firm does not offer this service" case the brief wants).
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from t2p.domain.pricing import parse_rule, price_line

GOLDEN_DIR = Path(__file__).resolve().parent.parent / "golden"
# The four brief transcripts first, then the adversarial/ambiguous cases, then anything else
# added later. services.json is the vocabulary, not a case.
BRIEF_CASES = ("t1.json", "t2.json", "t3.json", "t4.json")


def _case_files() -> list[str]:
    present = {p.name for p in GOLDEN_DIR.glob("*.json")} - {"services.json"}
    ordered = [name for name in BRIEF_CASES if name in present]
    ordered += sorted(present - set(BRIEF_CASES))
    return ordered


@dataclass(frozen=True)
class ExpectedLine:
    service: str
    quantity: int


@dataclass(frozen=True)
class ExpectedReview:
    about: str
    match_any: tuple[str, ...]


@dataclass(frozen=True)
class GoldenCase:
    name: str  # "t1"
    transcript_path: Path
    client_name_contains: tuple[str, ...]
    expected_lines: tuple[ExpectedLine, ...]
    expected_reviews: tuple[ExpectedReview, ...]
    optional_reviews: tuple[ExpectedReview, ...]
    forbidden_services: tuple[str, ...]
    max_line_items: int | None
    # What kind of case this is (golden, adversarial, ambiguous, edge_case, negative) and the
    # author's note on what it tests. Descriptive only: neither changes how a case is scored.
    tag: str = "golden"
    notes: str = ""

    @property
    def transcript(self) -> str:
        return self.transcript_path.read_text(encoding="utf-8")


def load_cases() -> list[GoldenCase]:
    transcripts = GOLDEN_DIR.parent / "transcripts"
    cases: list[GoldenCase] = []
    for filename in _case_files():
        data = json.loads((GOLDEN_DIR / filename).read_text(encoding="utf-8"))
        cases.append(
            GoldenCase(
                name=filename.removesuffix(".json"),
                transcript_path=transcripts / data["transcript"],
                client_name_contains=tuple(data.get("client_name_contains", ())),
                expected_lines=tuple(
                    ExpectedLine(item["service"], item["quantity"])
                    for item in data["expected_line_items"]
                ),
                expected_reviews=tuple(
                    ExpectedReview(item["about"], tuple(item["match_any"]))
                    for item in data["expected_review_items"]
                ),
                optional_reviews=tuple(
                    ExpectedReview(item["about"], tuple(item["match_any"]))
                    for item in data.get("optional_review_items", ())
                ),
                forbidden_services=tuple(data.get("forbidden_services", ())),
                max_line_items=data.get("max_line_items"),
                tag=data.get("tag", "golden"),
                notes=data.get("notes", ""),
            )
        )
    return cases


@dataclass(frozen=True)
class ExpectedProposal:
    """A golden case made concrete for one firm."""

    # service -> (the firm's code, expected quantity, expected line total in cents)
    priced: dict[str, tuple[str, int, int]]
    # services the case needs that the firm does not offer: expected to land in review
    unoffered: tuple[str, ...]
    expected_reviews: tuple[ExpectedReview, ...]
    optional_reviews: tuple[ExpectedReview, ...]
    # Codes that must NOT appear: the firm's codes for services this case forbids.
    forbidden_codes: frozenset[str] = frozenset()
    max_line_items: int | None = None

    @property
    def expected_total(self) -> int:
        return sum(total for _, _, total in self.priced.values())

    @property
    def expected_codes(self) -> dict[str, int]:
        """The firm's code -> expected quantity, for every priced line."""
        return {code: quantity for code, quantity, _ in self.priced.values()}


def expected_for_firm(case: GoldenCase, firm: Any) -> ExpectedProposal:
    """Resolve ``case`` against ``firm`` (sample or generated).

    ``firm`` must expose ``offers(service)``, ``code_of_service[service]`` and a ``fee_table``
    list of rows, which both the generated firms and the sample-firm adapter provide.
    """
    row_by_code = {row["code"]: row for row in firm.fee_table}
    priced: dict[str, tuple[str, int, int]] = {}
    unoffered: list[str] = []
    for line in case.expected_lines:
        if not firm.offers(line.service):
            unoffered.append(line.service)
            continue
        code = firm.code_of_service[line.service]
        row = row_by_code[code]
        rule_fields: dict[str, Any] = {"rule": row["rule"]}
        if "free_units" in row:
            rule_fields["free_units"] = row["free_units"]
        total = price_line(parse_rule(rule_fields), unit_price=row["unit_price"], quantity=line.quantity)
        priced[line.service] = (code, line.quantity, total)
    forbidden_codes = frozenset(
        firm.code_of_service[service]
        for service in case.forbidden_services
        if firm.offers(service)
    )
    return ExpectedProposal(
        priced=priced,
        unoffered=tuple(unoffered),
        expected_reviews=case.expected_reviews,
        optional_reviews=case.optional_reviews,
        forbidden_codes=forbidden_codes,
        max_line_items=case.max_line_items,
    )
