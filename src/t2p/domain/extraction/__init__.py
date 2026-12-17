"""From a transcript and a firm's fee table to proposal lines and review items.

Pure logic: the model call itself lives in ``t2p.services.extraction``.
"""

from t2p.domain.extraction.grounding import is_grounded
from t2p.domain.extraction.prompt import INSTRUCTIONS, PROMPT_VERSION, build_user_content
from t2p.domain.extraction.reconcile import (
    MAX_QUANTITY,
    ProposedLine,
    Reconciled,
    ReviewItem,
    ReviewKind,
    reconcile,
)
from t2p.domain.extraction.schema import ExtractedLineItem, ExtractedReviewItem, ModelExtraction
from t2p.domain.extraction.transcript import (
    MAX_TRANSCRIPT_CHARACTERS,
    InvalidTranscriptError,
    check_transcript,
    transcript_fingerprint,
)

__all__ = [
    "INSTRUCTIONS",
    "MAX_QUANTITY",
    "MAX_TRANSCRIPT_CHARACTERS",
    "PROMPT_VERSION",
    "ExtractedLineItem",
    "ExtractedReviewItem",
    "InvalidTranscriptError",
    "ModelExtraction",
    "ProposedLine",
    "Reconciled",
    "ReviewItem",
    "ReviewKind",
    "build_user_content",
    "check_transcript",
    "is_grounded",
    "reconcile",
    "transcript_fingerprint",
]
