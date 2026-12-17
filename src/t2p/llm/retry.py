"""How long to wait before trying a model call again."""

from dataclasses import dataclass


@dataclass(frozen=True)
class RetryPolicy:
    """Exponential backoff with full jitter, honouring the provider's ``Retry-After``.

    max_attempts:                total attempts for one call, the first included
    max_invalid_output_attempts: attempts allowed to return unusable output, since a model that
                                 keeps answering badly rarely improves on a third try
    deadline_seconds:            no retry is started that could not finish waiting before this
    """

    max_attempts: int = 4
    max_invalid_output_attempts: int = 2
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 30.0
    deadline_seconds: float = 180.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1 or self.max_invalid_output_attempts < 1:
            raise ValueError("attempt limits must be at least 1")
        if self.base_delay_seconds < 0 or self.max_delay_seconds < self.base_delay_seconds:
            raise ValueError("delays must satisfy 0 <= base_delay_seconds <= max_delay_seconds")

    def delay_before_retry(
        self, retry_number: int, *, retry_after: float | None, random_fraction: float
    ) -> float:
        """Seconds to wait before retry number ``retry_number`` (1 for the first retry).

        Full jitter (a random point between 0 and the exponential cap) spreads out workers that
        failed together, so they do not all retry at the same moment. When the provider names a
        wait (``Retry-After``) we never retry sooner than it asked.
        """
        cap = min(self.max_delay_seconds, self.base_delay_seconds * 2 ** (retry_number - 1))
        jittered = random_fraction * cap
        if retry_after is None:
            return jittered
        return max(retry_after, jittered)
