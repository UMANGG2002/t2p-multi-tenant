"""The shape the model must answer in, exactly as the brief specifies.

    {"client_name": str,
     "line_items":   [{"code": str, "quantity": int, "evidence": str}],
     "review_items": [{"reason": str, "evidence": str}]}

Pydantic validates every answer before anything uses it. Field descriptions are part of the
instructions the model sees, so they say what each field means, never anything firm-specific.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Evidence = Annotated[
    str,
    Field(
        max_length=2_000,
        description="The exact sentence from the transcript that justifies this, copied verbatim.",
    ),
]


class ExtractedLineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(
        max_length=200,
        description="A service code from the catalogue, copied exactly as written there.",
    )
    quantity: int = Field(
        description=(
            "How many units the prospect needs, following the service's quantity note. "
            "Count the total; never subtract free or included units."
        ),
    )
    evidence: Evidence


class ExtractedReviewItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(
        max_length=1_000,
        description="Why a person must decide this, in one short sentence.",
    )
    evidence: Evidence


class ModelExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_name: str = Field(
        max_length=300,
        description="The prospect's name as said in the call (both names for a couple).",
    )
    line_items: list[ExtractedLineItem] = Field(
        max_length=100,
        description="Services from the catalogue the prospect clearly wants now.",
    )
    review_items: list[ExtractedReviewItem] = Field(
        max_length=100,
        description="Anything uncertain or outside the catalogue that a person must decide.",
    )
