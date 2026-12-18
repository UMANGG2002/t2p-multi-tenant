"""LLM-as-judge: a second opinion on whether quoted evidence really supports what it's cited for.

Used by both the admin evaluation console and a firm's own "Evaluations" check. Deliberately
decoupled from any particular response shape: it returns the verdict and a one-sentence reason,
nothing else. It never changes a proposal, a line or a review item — this is advisory only, so a
line the judge disputes still stands; a caller can show the dispute, never auto-fix from it. That
boundary is deliberate: the whole design keeps model output away from the final number, and a
judge that could silently remove a line would be a second place for a model mistake to become a
wrong price.
"""

import hashlib
from dataclasses import dataclass

from pydantic import BaseModel, Field

from t2p.llm import ModelCallError, ModelGateway, StructuredCall


class _JudgeOutput(BaseModel):
    supported: bool
    reason: str = Field(max_length=300)


@dataclass(frozen=True)
class JudgeVerdict:
    supported: bool
    reason: str
    # The judge could not be asked. Not a dispute: callers leave it out of support rates.
    failed: bool = False


_LINE_INSTRUCTIONS = """\
You check one line of a priced proposal against the call transcript it came from. You are given
the service, the quantity claimed, and the exact sentence quoted as evidence for it.

Decide only: does that quoted evidence genuinely support the prospect wanting this service at
this quantity? Say no if the evidence is about something else, contradicts the claim, leaves the
quantity vague or unstated, or does not actually appear in the transcript as quoted. Give one
short, specific sentence why.
"""

_REVIEW_INSTRUCTIONS = """\
You check one review item raised on a proposal against the call transcript it came from. You are
given the stated reason it was raised and the exact sentence quoted as evidence for it.

Decide only: does that quoted evidence genuinely support raising this as something a person must
decide, for the reason given? Say no if the evidence does not actually appear in the transcript
as quoted, does not support the stated reason, or the reason does not read as something a person
actually needs to decide. Give one short, specific sentence why.
"""


JUDGE_VERSION = hashlib.sha256((_LINE_INSTRUCTIONS + _REVIEW_INSTRUCTIONS).encode()).hexdigest()[:12]


def judge_line(
    gateway: ModelGateway, transcript: str, *, service: str, quantity: int, evidence: str | None
) -> JudgeVerdict:
    user_content = (
        f"<transcript>\n{transcript}\n</transcript>\n\n"
        f"<line>\nservice: {service}\nquantity: {quantity}\n"
        f"evidence: {evidence or '(none quoted)'}\n</line>"
    )
    try:
        result = gateway.call(
            StructuredCall(
                instructions=_LINE_INSTRUCTIONS, user_content=user_content, output_type=_JudgeOutput
            )
        )
        return JudgeVerdict(result.output.supported, result.output.reason)
    except ModelCallError as error:
        return JudgeVerdict(False, f"judge call failed: {error}", failed=True)


def judge_review(gateway: ModelGateway, transcript: str, *, reason: str, evidence: str) -> JudgeVerdict:
    user_content = (
        f"<transcript>\n{transcript}\n</transcript>\n\n"
        f"<review_item>\nreason: {reason}\nevidence: {evidence}\n</review_item>"
    )
    try:
        result = gateway.call(
            StructuredCall(
                instructions=_REVIEW_INSTRUCTIONS, user_content=user_content, output_type=_JudgeOutput
            )
        )
        return JudgeVerdict(result.output.supported, result.output.reason)
    except ModelCallError as error:
        return JudgeVerdict(False, f"judge call failed: {error}", failed=True)
