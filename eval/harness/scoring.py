"""Scoring a proposal against a golden case made concrete for one firm.

Per the brief, each case reports: line-item precision and recall, whether quantities match,
whether the total matches exactly, and whether every expected review item was raised. It also
lists the *actual* misses, not only the numbers, because the misses are what a reader learns
from.

Definitions:

- A **line is correct** when the firm's expected code appears on the proposal with the
  expected quantity. Precision is correct / proposed; recall is correct / expected.
- **Quantities match** only when every expected line is present at its expected quantity (a
  stricter, all-or-nothing view than recall, which the brief asks for separately).
- **Total matches** when the proposal's total equals the expected total to the cent.
- A **review item is raised** when some review item on the proposal mentions it (any of the
  case's keywords, case-insensitively). A service the firm does not offer must appear in
  review too, since it cannot be priced.
"""

from dataclasses import dataclass, field

from eval.harness.golden import ExpectedProposal, ExpectedReview


@dataclass(frozen=True)
class ProposalFacts:
    """What a scorer needs from a proposal, independent of API shape."""

    lines: dict[str, int]  # code -> quantity
    total: int  # cents
    review_texts: tuple[str, ...]  # reason + evidence of each review item, lowercased by caller


@dataclass(frozen=True)
class LineMiss:
    code: str
    expected_quantity: int | None  # None: the line should not be there at all
    actual_quantity: int | None  # None: the line is missing


@dataclass(frozen=True)
class ReviewMiss:
    about: str
    keywords: tuple[str, ...]


@dataclass(frozen=True)
class CaseScore:
    case: str
    firm: str
    firm_kind: str  # "sample" or "generated"
    # line-item scoring
    expected_line_count: int
    proposed_line_count: int
    correct_line_count: int
    quantities_match: bool
    # totals
    expected_total: int
    actual_total: int
    total_matches: bool
    # reviews
    expected_review_count: int
    raised_review_count: int
    # the actual misses
    missing_lines: tuple[LineMiss, ...] = ()
    extra_lines: tuple[LineMiss, ...] = ()
    wrong_quantity_lines: tuple[LineMiss, ...] = ()
    missing_reviews: tuple[ReviewMiss, ...] = ()

    @property
    def precision(self) -> float | None:
        if self.proposed_line_count == 0:
            return None if self.expected_line_count else 1.0
        return self.correct_line_count / self.proposed_line_count

    @property
    def recall(self) -> float | None:
        if self.expected_line_count == 0:
            return None if self.proposed_line_count else 1.0
        return self.correct_line_count / self.expected_line_count

    @property
    def reviews_all_raised(self) -> bool:
        return self.raised_review_count == self.expected_review_count

    @property
    def is_perfect(self) -> bool:
        return (
            not self.missing_lines
            and not self.extra_lines
            and not self.wrong_quantity_lines
            and self.total_matches
            and self.reviews_all_raised
        )


def score(
    expected: ExpectedProposal, actual: ProposalFacts, *, case: str, firm: str, firm_kind: str
) -> CaseScore:
    expected_codes = expected.expected_codes  # code -> expected quantity

    correct = 0
    missing: list[LineMiss] = []
    wrong_quantity: list[LineMiss] = []
    for code, want in expected_codes.items():
        if code not in actual.lines:
            missing.append(LineMiss(code, want, None))
        elif actual.lines[code] != want:
            wrong_quantity.append(LineMiss(code, want, actual.lines[code]))
        else:
            correct += 1

    # Any line that is not an expected one is an extra. A forbidden code (a service this case
    # says must not appear) and a breach of max_line_items are the sharpest extras: they are
    # what the adversarial cases look for (an invented service, a prompt-injection line).
    extra = [
        LineMiss(code, None, quantity)
        for code, quantity in actual.lines.items()
        if code not in expected_codes
    ]

    # Reviews: each expected review, plus one for every service the firm does not offer.
    review_targets = list(expected.expected_reviews)
    for service in expected.unoffered:
        review_targets.append(
            ExpectedReview(about=f"unoffered:{service}", match_any=_service_keywords(service))
        )

    raised = 0
    missing_reviews: list[ReviewMiss] = []
    for target in review_targets:
        if _mentions(actual.review_texts, target.match_any):
            raised += 1
        else:
            missing_reviews.append(ReviewMiss(target.about, target.match_any))

    quantities_match = not missing and not wrong_quantity

    return CaseScore(
        case=case,
        firm=firm,
        firm_kind=firm_kind,
        expected_line_count=len(expected_codes),
        proposed_line_count=len(actual.lines),
        correct_line_count=correct,
        quantities_match=quantities_match,
        expected_total=expected.expected_total,
        actual_total=actual.total,
        total_matches=actual.total == expected.expected_total,
        expected_review_count=len(review_targets),
        raised_review_count=raised,
        missing_lines=tuple(missing),
        extra_lines=tuple(extra),
        wrong_quantity_lines=tuple(wrong_quantity),
        missing_reviews=tuple(missing_reviews),
    )


# Keywords that say a service was discussed, for the "firm does not offer it -> review" case.
_SERVICE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "individual_return": ("personal return", "individual return", "1040"),
    "sole_prop_business": ("business", "self-employed", "freelance", "sole prop"),
    "s_corp_return": ("s corp", "s-corp", "company return", "corporation"),
    "rental_property": ("rental", "rental propert"),
    "k1_forms": ("k-1", "k1", "partnership"),
    "extra_state": ("state", "new jersey", "out-of-state"),
    "bookkeeping_monthly": ("bookkeep", "books"),
    "planning_meeting": ("planning", "plan", "meeting", "quarterly"),
}


def _service_keywords(service: str) -> tuple[str, ...]:
    return _SERVICE_KEYWORDS.get(service, (service.replace("_", " "),))


def _mentions(texts: tuple[str, ...], keywords: tuple[str, ...]) -> bool:
    lowered = [keyword.lower() for keyword in keywords]
    return any(any(keyword in text for keyword in lowered) for text in texts)
