"""Why a model call failed, and whether trying again can help.

Every failure is one ``FailureKind``. The kind alone decides retrying, so the policy reads the
same whichever provider is configured.
"""

from enum import StrEnum
from typing import Self


class FailureKind(StrEnum):
    # Worth retrying: the same request may well succeed later.
    RATE_LIMITED = "rate_limited"
    TIMEOUT = "timeout"
    UNAVAILABLE = "unavailable"
    INVALID_OUTPUT = "invalid_output"

    # Not worth retrying: the request itself, or the configuration, must change.
    AUTHENTICATION = "authentication"
    QUOTA_EXHAUSTED = "quota_exhausted"
    MODEL_NOT_FOUND = "model_not_found"
    NOT_CONFIGURED = "not_configured"
    UNSUPPORTED = "unsupported"
    REQUEST_REJECTED = "request_rejected"
    CONTENT_FILTERED = "content_filtered"
    DEADLINE_EXCEEDED = "deadline_exceeded"


RETRYABLE = frozenset(
    {
        FailureKind.RATE_LIMITED,
        FailureKind.TIMEOUT,
        FailureKind.UNAVAILABLE,
        FailureKind.INVALID_OUTPUT,
    }
)

# Failures that will hit every request the same way. A batch should stop rather than repeat them.
AFFECTS_EVERY_REQUEST = frozenset(
    {
        FailureKind.AUTHENTICATION,
        FailureKind.QUOTA_EXHAUSTED,
        FailureKind.MODEL_NOT_FOUND,
        FailureKind.NOT_CONFIGURED,
    }
)


class ModelCallError(Exception):
    """A model call that produced no usable output."""

    def __init__(
        self,
        kind: FailureKind,
        detail: str,
        *,
        retry_after: float | None = None,
        attempts: int = 1,
    ) -> None:
        super().__init__(f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail
        self.retry_after = retry_after
        self.attempts = attempts

    @property
    def retryable(self) -> bool:
        return self.kind in RETRYABLE

    @property
    def affects_every_request(self) -> bool:
        return self.kind in AFFECTS_EVERY_REQUEST

    def after(self, attempts: int) -> Self:
        """The same failure, recording how many attempts were made in total."""
        failed = type(self)(self.kind, self.detail, retry_after=self.retry_after, attempts=attempts)
        failed.__cause__ = self.__cause__
        return failed
