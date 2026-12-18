"""The one entry point for model calls: ``ModelGateway.call(StructuredCall(...))``.

It owns everything that should behave the same on every provider:

- retries, by failure kind (see ``errors``), with backoff from ``RetryPolicy``;
- a limit on concurrent calls per process (``concurrency``);
- a shared pause after a rate limit, so one 429 slows every caller instead of each worker
  discovering the limit for itself;
- output mode: ``auto`` asks for structured output through tool calling and, if the model does
  not support that, switches to describing the schema in the prompt.

A ``ModelBackend`` makes exactly one attempt; the gateway decides whether there is another.
"""

import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel

from t2p.llm.errors import FailureKind, ModelCallError
from t2p.llm.retry import RetryPolicy

OutputMode = Literal["auto", "tool", "native", "prompted"]
AttemptMode = Literal["tool", "native", "prompted"]


@dataclass(frozen=True)
class StructuredCall[T: BaseModel]:
    """Instructions, the user's content, and the Pydantic model the answer must match."""

    instructions: str
    user_content: str
    output_type: type[T]


@dataclass(frozen=True)
class AttemptResult[T: BaseModel]:
    output: T
    input_tokens: int | None
    output_tokens: int | None
    raw_messages: bytes  # the full exchange, kept for audit and debugging


@dataclass(frozen=True)
class CallMetadata:
    model: str
    output_mode: AttemptMode
    attempts: int
    latency_ms: int
    input_tokens: int | None
    output_tokens: int | None


@dataclass(frozen=True)
class StructuredResult[T: BaseModel]:
    output: T
    metadata: CallMetadata
    raw_messages: bytes


class ModelBackend(Protocol):
    """Makes one attempt. Raises ``ModelCallError`` for any failure of the model call."""

    @property
    def model_name(self) -> str: ...

    def attempt[T: BaseModel](
        self, call: StructuredCall[T], *, mode: AttemptMode
    ) -> AttemptResult[T]: ...


class ThreadLocalBackend:
    """Gives every OS thread its own backend, built lazily from ``factory`` on first use.

    A backend's model usually owns a real async HTTP client whose internals (locks, events)
    bind to whichever asyncio event loop first touches them. A sync call that bridges to async
    code (Pydantic AI's ``run_sync``) opens a fresh event loop per call, so one backend shared
    across threads corrupts under real concurrency: two threads' calls can overlap, and the
    second one crashes with "bound to a different event loop" — or worse, wedges the shared
    client for every caller, including ones on the request path. ``ModelGateway``'s own
    concurrency limit is a thread count, so this isolation is what makes that limit safe.
    """

    def __init__(self, factory: Callable[[], ModelBackend]) -> None:
        self._factory = factory
        self._local = threading.local()

    @property
    def model_name(self) -> str:
        return self._backend().model_name

    def attempt[T: BaseModel](
        self, call: StructuredCall[T], *, mode: AttemptMode
    ) -> AttemptResult[T]:
        return self._backend().attempt(call, mode=mode)

    def _backend(self) -> ModelBackend:
        backend: ModelBackend | None = getattr(self._local, "backend", None)
        if backend is None:
            backend = self._factory()
            self._local.backend = backend
        return backend


class ModelGateway:
    def __init__(
        self,
        backend: ModelBackend,
        policy: RetryPolicy,
        *,
        output_mode: OutputMode = "auto",
        concurrency: int = 4,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        random_fraction: Callable[[], float] = random.random,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency must be at least 1")
        self._backend = backend
        self._policy = policy
        self._output_mode: OutputMode = output_mode
        self._slots = threading.BoundedSemaphore(concurrency)
        self._sleep = sleep
        self._clock = clock
        self._random_fraction = random_fraction
        self._cooldown_lock = threading.Lock()
        self._cooldown_until = 0.0

    @property
    def model_name(self) -> str:
        return self._backend.model_name

    def call[T: BaseModel](self, call: StructuredCall[T]) -> StructuredResult[T]:
        """Run ``call`` until it succeeds or a retry cannot help. Raises ``ModelCallError``."""
        policy = self._policy
        started = self._clock()
        deadline = started + policy.deadline_seconds
        mode = self._first_mode()
        attempts = 0
        invalid_outputs = 0

        while True:
            self._wait_for_cooldown()
            attempts += 1
            try:
                with self._slots:
                    result = self._backend.attempt(call, mode=mode)
            except ModelCallError as failure:
                error = failure
            else:
                return StructuredResult(
                    output=result.output,
                    metadata=CallMetadata(
                        model=self._backend.model_name,
                        output_mode=mode,
                        attempts=attempts,
                        latency_ms=round((self._clock() - started) * 1000),
                        input_tokens=result.input_tokens,
                        output_tokens=result.output_tokens,
                    ),
                    raw_messages=result.raw_messages,
                )

            if self._should_fall_back_to_prompted(error, mode):
                mode = "prompted"
                continue

            delay = policy.delay_before_retry(
                attempts, retry_after=error.retry_after, random_fraction=self._random_fraction()
            )
            if error.kind is FailureKind.RATE_LIMITED:
                # Recorded even if this caller gives up: everyone else should still back off.
                self._pause_everyone(delay)

            if not error.retryable or attempts >= policy.max_attempts:
                raise error.after(attempts)
            if error.kind is FailureKind.INVALID_OUTPUT:
                invalid_outputs += 1
                if invalid_outputs >= policy.max_invalid_output_attempts:
                    raise error.after(attempts)
            if self._clock() + delay > deadline:
                raise ModelCallError(
                    FailureKind.DEADLINE_EXCEEDED,
                    f"gave up after {attempts} attempt(s): waiting {delay:.1f}s more would pass "
                    f"the {policy.deadline_seconds:.0f}s deadline (last failure: {error})",
                    attempts=attempts,
                ) from error
            if error.kind is not FailureKind.RATE_LIMITED:  # a rate limit waits in the shared pause
                self._sleep(delay)

    def _first_mode(self) -> AttemptMode:
        output_mode = self._output_mode
        if output_mode == "auto":
            return "tool"
        return output_mode

    def _should_fall_back_to_prompted(self, error: ModelCallError, mode: AttemptMode) -> bool:
        return (
            self._output_mode == "auto"
            and mode != "prompted"
            and error.kind is FailureKind.UNSUPPORTED
        )

    def _pause_everyone(self, seconds: float) -> None:
        with self._cooldown_lock:
            self._cooldown_until = max(self._cooldown_until, self._clock() + seconds)

    def _wait_for_cooldown(self) -> None:
        with self._cooldown_lock:
            remaining = self._cooldown_until - self._clock()
        if remaining > 0:
            self._sleep(remaining)
