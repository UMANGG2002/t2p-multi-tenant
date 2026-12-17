"""One extraction: transcript plus fee table in, reconciled lines and review items out.

Nothing is stored here; the proposal service (next stage) persists the result. The model call
happens outside any database transaction, so a slow model never holds a connection.
"""

from dataclasses import dataclass

from t2p.domain.extraction import (
    INSTRUCTIONS,
    PROMPT_VERSION,
    ModelExtraction,
    Reconciled,
    build_user_content,
    check_transcript,
    reconcile,
)
from t2p.domain.fee_table import FeeTable
from t2p.llm import CallMetadata, ModelGateway, StructuredCall


class EmptyFeeTableError(ValueError):
    """The firm has no services to choose from, so there is nothing to extract."""


@dataclass(frozen=True)
class Extraction:
    reconciled: Reconciled
    raw_output: ModelExtraction  # exactly what the model answered, kept for audit
    metadata: CallMetadata
    raw_messages: bytes
    prompt_version: str


def extract(gateway: ModelGateway, fee_table: FeeTable, transcript: str) -> Extraction:
    """Raises ``InvalidTranscriptError``, ``EmptyFeeTableError`` or ``ModelCallError``."""
    check_transcript(transcript)
    if fee_table.is_empty:
        raise EmptyFeeTableError("the firm's fee table is empty; add services before proposals")

    result = gateway.call(
        StructuredCall(
            instructions=INSTRUCTIONS,
            user_content=build_user_content(fee_table, transcript),
            output_type=ModelExtraction,
        )
    )
    return Extraction(
        reconciled=reconcile(result.output, fee_table, transcript),
        raw_output=result.output,
        metadata=result.metadata,
        raw_messages=result.raw_messages,
        prompt_version=PROMPT_VERSION,
    )
