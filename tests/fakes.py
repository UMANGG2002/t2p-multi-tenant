"""Test doubles shared across test modules."""

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel

from t2p.llm import ModelCallError, StructuredCall
from t2p.llm.gateway import AttemptMode, AttemptResult

Outcome = BaseModel | ModelCallError | Callable[[StructuredCall[BaseModel]], BaseModel]


@dataclass
class ScriptedBackend:
    """A model backend that plays back a script, one outcome per attempt.

    Each outcome is an output to return, a ``ModelCallError`` to raise, or a function of the
    call that returns an output. The last outcome repeats once the script runs out.
    """

    script: Sequence[Outcome]
    model_name: str = "scripted:model"
    calls: list[tuple[AttemptMode, StructuredCall[BaseModel]]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def attempt[T: BaseModel](
        self, call: StructuredCall[T], *, mode: AttemptMode
    ) -> AttemptResult[T]:
        with self._lock:
            index = len(self.calls)
            self.calls.append((mode, call))  # type: ignore[arg-type]
        outcome = self.script[min(index, len(self.script) - 1)]
        if isinstance(outcome, ModelCallError):
            raise outcome
        output = (
            outcome(call) if callable(outcome) and not isinstance(outcome, BaseModel) else outcome
        )  # type: ignore[arg-type]
        return AttemptResult(
            output=output,  # type: ignore[arg-type]
            input_tokens=10,
            output_tokens=5,
            raw_messages=b"[]",
        )

    @property
    def modes(self) -> list[AttemptMode]:
        return [mode for mode, _ in self.calls]


class FakeClock:
    """A clock that only moves when ``sleep`` is called, so retry waits take no real time."""

    def __init__(self) -> None:
        self.now = 1_000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class TranscriptModel:
    """A model backend that answers by transcript, for tests that go through the API.

    A test says what the "model" answers for a transcript with ``answer(transcript, output)``;
    the output may also be a ``ModelCallError`` to raise. An unregistered transcript fails the
    test loudly instead of returning something made up.
    """

    model_name = "fake:transcript-model"

    def __init__(self) -> None:
        self._answers: dict[str, BaseModel | ModelCallError] = {}
        self.transcripts: list[str] = []  # every transcript the model was asked about
        self._lock = threading.Lock()

    def answer(self, transcript: str, output: BaseModel | ModelCallError) -> None:
        self._answers[transcript] = output

    def attempt[T: BaseModel](
        self, call: StructuredCall[T], *, mode: AttemptMode
    ) -> AttemptResult[T]:
        transcript = call.user_content.split("<transcript>\n", 1)[1].rsplit("\n</transcript>", 1)[0]
        with self._lock:
            self.transcripts.append(transcript)
        if transcript not in self._answers:
            raise AssertionError(f"the test gave no model answer for: {transcript[:80]!r}")
        output = self._answers[transcript]
        if isinstance(output, ModelCallError):
            raise output
        return AttemptResult(
            output=output,  # type: ignore[arg-type]
            input_tokens=100,
            output_tokens=20,
            raw_messages=b"[]",
        )
