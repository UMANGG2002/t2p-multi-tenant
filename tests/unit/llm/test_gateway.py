"""The gateway's retry rules, output-mode fallback, shared rate-limit pause and concurrency cap."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import BaseModel

from t2p.llm import FailureKind, ModelCallError, ModelGateway, RetryPolicy, StructuredCall
from t2p.llm.gateway import ThreadLocalBackend
from tests.fakes import FakeClock, ScriptedBackend


class Answer(BaseModel):
    value: str


CALL = StructuredCall(instructions="Answer.", user_content="Question?", output_type=Answer)
OK = Answer(value="ok")


def failure(kind: FailureKind, retry_after: float | None = None) -> ModelCallError:
    return ModelCallError(kind, f"simulated {kind}", retry_after=retry_after)


def gateway(
    backend: ScriptedBackend,
    clock: FakeClock,
    *,
    policy: RetryPolicy | None = None,
    output_mode: str = "auto",
    random_fraction: float = 1.0,
) -> ModelGateway:
    return ModelGateway(
        backend,
        policy or RetryPolicy(),
        output_mode=output_mode,  # type: ignore[arg-type]
        sleep=clock.sleep,
        clock=clock,
        random_fraction=lambda: random_fraction,
    )


# ------------------------------------------------------------------ success


def test_success_on_the_first_attempt_reports_metadata() -> None:
    clock = FakeClock()

    result = gateway(ScriptedBackend([OK]), clock).call(CALL)

    assert result.output == OK
    assert result.metadata.attempts == 1
    assert result.metadata.output_mode == "tool"
    assert result.metadata.model == "scripted:model"
    assert (result.metadata.input_tokens, result.metadata.output_tokens) == (10, 5)
    assert clock.sleeps == []


# ------------------------------------------------------------------ retried failures


@pytest.mark.parametrize(
    "kind", [FailureKind.RATE_LIMITED, FailureKind.TIMEOUT, FailureKind.UNAVAILABLE]
)
def test_transient_failures_are_retried_until_success(kind: FailureKind) -> None:
    clock = FakeClock()
    backend = ScriptedBackend([failure(kind), failure(kind), OK])

    result = gateway(backend, clock).call(CALL)

    assert result.output == OK
    assert result.metadata.attempts == 3
    assert len(backend.calls) == 3


def test_retries_stop_at_max_attempts_and_report_them() -> None:
    clock = FakeClock()
    backend = ScriptedBackend([failure(FailureKind.TIMEOUT)])

    with pytest.raises(ModelCallError) as caught:
        gateway(backend, clock, policy=RetryPolicy(max_attempts=3)).call(CALL)

    assert caught.value.kind is FailureKind.TIMEOUT
    assert caught.value.attempts == 3
    assert len(backend.calls) == 3


def test_backoff_doubles_up_to_the_cap() -> None:
    clock = FakeClock()
    backend = ScriptedBackend([failure(FailureKind.UNAVAILABLE)] * 5 + [OK])
    policy = RetryPolicy(max_attempts=6, base_delay_seconds=1, max_delay_seconds=5)

    gateway(backend, clock, policy=policy, random_fraction=1.0).call(CALL)

    assert clock.sleeps == [1, 2, 4, 5, 5]


def test_jitter_waits_a_random_part_of_the_backoff() -> None:
    clock = FakeClock()
    backend = ScriptedBackend([failure(FailureKind.UNAVAILABLE)] * 3 + [OK])

    gateway(backend, clock, random_fraction=0.25).call(CALL)

    assert clock.sleeps == [0.25, 0.5, 1.0]


def test_retry_after_from_the_provider_is_honoured() -> None:
    clock = FakeClock()
    backend = ScriptedBackend([failure(FailureKind.RATE_LIMITED, retry_after=12), OK])

    gateway(backend, clock, random_fraction=0.0).call(CALL)

    assert clock.sleeps == [12]


def test_invalid_output_gets_fewer_attempts_than_transient_failures() -> None:
    clock = FakeClock()
    backend = ScriptedBackend([failure(FailureKind.INVALID_OUTPUT)])
    policy = RetryPolicy(max_attempts=4, max_invalid_output_attempts=2)

    with pytest.raises(ModelCallError) as caught:
        gateway(backend, clock, policy=policy).call(CALL)

    assert caught.value.kind is FailureKind.INVALID_OUTPUT
    assert caught.value.attempts == 2


def test_invalid_output_then_a_good_answer_succeeds() -> None:
    clock = FakeClock()

    result = gateway(ScriptedBackend([failure(FailureKind.INVALID_OUTPUT), OK]), clock).call(CALL)

    assert result.metadata.attempts == 2


def test_no_retry_starts_if_waiting_would_pass_the_deadline() -> None:
    clock = FakeClock()
    backend = ScriptedBackend([failure(FailureKind.RATE_LIMITED, retry_after=500), OK])

    with pytest.raises(ModelCallError) as caught:
        gateway(backend, clock, policy=RetryPolicy(deadline_seconds=60)).call(CALL)

    assert caught.value.kind is FailureKind.DEADLINE_EXCEEDED
    assert caught.value.attempts == 1
    assert "rate_limited" in caught.value.detail
    assert clock.sleeps == []


# ------------------------------------------------------------------ failures not retried


@pytest.mark.parametrize(
    "kind",
    [
        FailureKind.AUTHENTICATION,
        FailureKind.QUOTA_EXHAUSTED,
        FailureKind.MODEL_NOT_FOUND,
        FailureKind.NOT_CONFIGURED,
        FailureKind.REQUEST_REJECTED,
        FailureKind.CONTENT_FILTERED,
    ],
)
def test_failures_that_retrying_cannot_fix_fail_immediately(kind: FailureKind) -> None:
    clock = FakeClock()
    backend = ScriptedBackend([failure(kind), OK])

    with pytest.raises(ModelCallError) as caught:
        gateway(backend, clock).call(CALL)

    assert caught.value.kind is kind
    assert caught.value.attempts == 1
    assert clock.sleeps == []


@pytest.mark.parametrize(
    ("kind", "stops_a_batch"),
    [
        (FailureKind.AUTHENTICATION, True),
        (FailureKind.QUOTA_EXHAUSTED, True),
        (FailureKind.MODEL_NOT_FOUND, True),
        (FailureKind.NOT_CONFIGURED, True),
        (FailureKind.CONTENT_FILTERED, False),
        (FailureKind.INVALID_OUTPUT, False),
        (FailureKind.TIMEOUT, False),
    ],
)
def test_failures_that_affect_every_request_are_marked(
    kind: FailureKind, stops_a_batch: bool
) -> None:
    assert failure(kind).affects_every_request is stops_a_batch


# ------------------------------------------------------------------ output mode


def test_auto_mode_falls_back_to_prompted_output_when_tools_are_unsupported() -> None:
    clock = FakeClock()
    backend = ScriptedBackend([failure(FailureKind.UNSUPPORTED), OK])

    result = gateway(backend, clock, output_mode="auto").call(CALL)

    assert backend.modes == ["tool", "prompted"]
    assert result.metadata.output_mode == "prompted"
    assert clock.sleeps == []


def test_an_explicit_mode_does_not_fall_back() -> None:
    backend = ScriptedBackend([failure(FailureKind.UNSUPPORTED), OK])

    with pytest.raises(ModelCallError) as caught:
        gateway(backend, FakeClock(), output_mode="native").call(CALL)

    assert caught.value.kind is FailureKind.UNSUPPORTED
    assert backend.modes == ["native"]


def test_prompted_mode_that_is_unsupported_does_not_loop() -> None:
    backend = ScriptedBackend([failure(FailureKind.UNSUPPORTED)])

    with pytest.raises(ModelCallError):
        gateway(backend, FakeClock(), output_mode="auto").call(CALL)

    assert backend.modes == ["tool", "prompted"]


# ------------------------------------------------------------------ shared behaviour


def test_a_rate_limit_pauses_the_next_call_too() -> None:
    """One caller's 429 makes the next caller wait instead of hitting the limit again."""
    clock = FakeClock()
    shared = gateway(
        ScriptedBackend([failure(FailureKind.RATE_LIMITED, retry_after=10), OK]),
        clock,
        policy=RetryPolicy(max_attempts=1),
        random_fraction=0.0,
    )
    with pytest.raises(ModelCallError):
        shared.call(CALL)  # no retries allowed, but the pause is recorded
    assert clock.sleeps == []

    shared.call(CALL)

    assert clock.sleeps == [10]


def test_concurrent_calls_never_exceed_the_limit() -> None:
    active = 0
    highest = 0
    lock = threading.Lock()

    def slow_answer(_: object) -> Answer:
        nonlocal active, highest
        with lock:
            active += 1
            highest = max(highest, active)
        time.sleep(0.02)
        with lock:
            active -= 1
        return OK

    shared = ModelGateway(ScriptedBackend([slow_answer]), RetryPolicy(), concurrency=2)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: shared.call(CALL), range(8)))

    assert len(results) == 8
    assert highest == 2


# ------------------------------------------------------------------ configuration


@pytest.mark.parametrize(
    "arguments",
    [
        {"max_attempts": 0},
        {"max_invalid_output_attempts": 0},
        {"base_delay_seconds": -1},
        {"base_delay_seconds": 5, "max_delay_seconds": 1},
    ],
)
def test_impossible_retry_policies_are_refused(arguments: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="must"):
        RetryPolicy(**arguments)  # type: ignore[arg-type]


def test_concurrency_must_be_positive() -> None:
    with pytest.raises(ValueError, match="concurrency"):
        ModelGateway(ScriptedBackend([OK]), RetryPolicy(), concurrency=0)


# ------------------------------------------------------------------ ThreadLocalBackend


def test_thread_local_backend_reuses_one_backend_within_a_thread() -> None:
    built: list[int] = []

    def factory() -> ScriptedBackend:
        built.append(threading.get_ident())
        return ScriptedBackend([OK])

    backend = ThreadLocalBackend(factory)
    backend.attempt(CALL, mode="tool")
    backend.attempt(CALL, mode="tool")

    assert built == [threading.get_ident()]  # built exactly once, cached for the second call


def test_thread_local_backend_gives_each_thread_its_own() -> None:
    """A shared model's live HTTP client is not safe across threads (see ThreadLocalBackend's
    docstring): each thread must get a distinct backend instance, never the same one.

    Instances are kept in ``created`` so none are garbage-collected mid-test: a short-lived
    per-thread object reclaimed right after its thread exits can get its address reused by the
    next thread's object, which would make an ``id()`` comparison falsely pass.
    """
    created: list[ScriptedBackend] = []
    lock = threading.Lock()

    def factory() -> ScriptedBackend:
        instance = ScriptedBackend([OK])
        with lock:
            created.append(instance)
        return instance

    backend = ThreadLocalBackend(factory)
    threads = [threading.Thread(target=lambda: backend.attempt(CALL, mode="tool")) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(created) == len(threads)  # the factory ran once per thread
    assert len({id(instance) for instance in created}) == len(threads)  # each instance distinct
