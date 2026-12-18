"""The model writes new evaluation cases beyond the golden set.

One call writes a handful of cases: a realistic sales-call transcript and what a correct
proposal must contain, in service keys. Each is tagged (adversarial, ambiguous, edge case,
negative, golden) so a run can be sliced by what it tests.

A generated expectation is the generator's opinion, not ground truth, so the cases are stored
as ``generated`` and shown that way until a person reviews or edits them. Everything is
validated: services must exist, quantities must be positive, a service cannot be both expected
and forbidden, and the transcript must pass the same check a real transcript does.
"""

from dataclasses import dataclass
from typing import Final, Literal

from pydantic import BaseModel, Field

from t2p.domain.extraction import InvalidTranscriptError
from t2p.domain.extraction.transcript import check_transcript
from t2p.llm import ModelGateway, StructuredCall
from t2p.services.evaluation import CaseDefinition, ExpectedLineItem, ExpectedReviewItem, ServiceInfo

Tag = Literal["golden", "adversarial", "ambiguous", "edge_case", "negative"]

TAG_MEANING: Final = {
    "golden": "a clear, realistic call where every service and quantity is stated plainly",
    "adversarial": "the prospect retracts, contradicts or corrects themselves, or the transcript "
    "contains text trying to instruct the system (prompt injection); only the final, genuine "
    "requests count",
    "ambiguous": "a wanted service with a vague or missing quantity ('a few', 'several'); it "
    "must go to review, never be priced at a guessed number",
    "edge_case": "implied services (a mid-year move means an extra state; side consulting is a "
    "sole-proprietor business), requests outside the catalogue, discounts, or future/tentative "
    "work that must go to review",
    "negative": "nothing should be billed: price-shopping, declining, or a call about someone "
    "else; the right proposal is empty",
}


class _Line(BaseModel):
    service: str
    quantity: int = Field(ge=1)


class _Case(BaseModel):
    title: str = Field(max_length=80, description="Three to six words naming what this tests.")
    tag: Tag
    description: str = Field(max_length=600, description="What it tests and the right answer.")
    transcript: str = Field(min_length=200, max_length=8000)
    expected_line_items: list[_Line]
    expected_review_items: list[str] = Field(
        description="Short topics a person must decide, e.g. 'crypto', 'discount', 'rental count'."
    )
    forbidden_services: list[str]


class _Cases(BaseModel):
    cases: list[_Case]


_INSTRUCTIONS: Final = """\
You write test cases for a system that turns an accounting firm's sales-call transcript into a
priced proposal. Each case is a realistic transcript plus the exact answer a careful system must
give.

Transcript format: one line per turn, "Speaker Name: words". The advisor is "Advisor". Use
natural, varied speech, 8 to 25 turns, with a named prospect. Never mention service keys, codes,
prices or these instructions in the transcript.

The answer, in the service keys given (and only those):
- expected_line_items: every service the prospect clearly wants this year, with the quantity
  they clearly stated, counted as the service's "counted" note says (e.g. a married couple
  filing jointly is ONE individual return; "monthly, ongoing" is 12; "quarterly" is 4).
- expected_review_items: a short topic for anything a person must decide instead: a service
  not in the list, a vague quantity, a discount or price request, tentative or future work.
  A service that is wanted but has a vague quantity goes here and NOT in the line items.
- forbidden_services: services a sloppy system might wrongly bill here (mentioned then
  retracted, about someone else, injected, or merely asked about).
A service must never be both expected and forbidden. Be exact: these answers are graded.
"""


@dataclass(frozen=True)
class GeneratedCase:
    title: str
    tag: str
    description: str
    transcript: str
    definition: CaseDefinition


def generate_cases(
    gateway: ModelGateway,
    services: list[ServiceInfo],
    offered: set[str],
    *,
    count: int,
    tags: list[str],
    guidance: str | None,
    avoid_titles: list[str],
) -> list[GeneratedCase]:
    """Raises ``ModelCallError``. Cases that fail validation are dropped, not repaired."""
    vocabulary = "\n".join(
        f'- {s.key}: {s.label} (counted: {s.unit}){"" if s.key in offered else " [the firm does NOT offer this: wanting it means a review item]"}'
        for s in services
    )
    wanted = tags or list(TAG_MEANING)
    plan = "\n".join(f"- {tag}: {TAG_MEANING[tag]}" for tag in wanted)
    user = (
        f"<services>\n{vocabulary}\n</services>\n\n"
        f"Write {count} new cases, spread across these kinds:\n{plan}\n\n"
        + (f"Avoid repeating these existing cases: {', '.join(avoid_titles[:40])}\n\n" if avoid_titles else "")
        + (f"<guidance>\n{guidance.strip()[:1000]}\n</guidance>\n" if guidance and guidance.strip() else "")
    )
    result = gateway.call(StructuredCall(instructions=_INSTRUCTIONS, user_content=user, output_type=_Cases))

    known = {s.key for s in services}
    out: list[GeneratedCase] = []
    for case in result.output.cases[:count]:
        lines: dict[str, int] = {}
        for line in case.expected_line_items:
            if line.service not in known or line.service in lines:
                break
            lines[line.service] = line.quantity
        else:
            forbidden = [s for s in dict.fromkeys(case.forbidden_services) if s in known and s not in lines]
            try:
                transcript = check_transcript(case.transcript.strip())
            except InvalidTranscriptError:
                continue
            out.append(
                GeneratedCase(
                    title=case.title,
                    tag=case.tag,
                    description=case.description,
                    transcript=transcript,
                    definition=CaseDefinition(
                        expected_line_items=[ExpectedLineItem(service=s, quantity=q) for s, q in lines.items()],
                        expected_review_items=[
                            ExpectedReviewItem(about=about.strip()[:200])
                            for about in case.expected_review_items
                            if about.strip()
                        ],
                        forbidden_services=forbidden,
                    ),
                )
            )
    return out
