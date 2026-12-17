"""The background worker loop: it starts, works, survives a bug, and stops."""

import threading
import time
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel
from sqlalchemy import Engine, text

from t2p.db import tenant_tx
from t2p.domain.extraction import ModelExtraction, transcript_fingerprint
from t2p.domain.imports import ItemState, simhash
from t2p.llm import ModelGateway, RetryPolicy, StructuredCall
from t2p.llm.gateway import AttemptMode, AttemptResult
from t2p.repositories import imports as repository
from t2p.repositories.imports import NewItem
from t2p.services.imports import process_next
from t2p.workers.imports import start_workers, work_once
from tests.integration.factories import seed_firm

pytestmark = pytest.mark.integration

TRANSCRIPT = "Prospect: I would like one A, please, and nothing else for now."
ANSWER = ModelExtraction.model_validate(
    {
        "client_name": "Pat",
        "line_items": [{"code": "A", "quantity": 1, "evidence": "I would like one A, please"}],
        "review_items": [],
    }
)


class Model:
    model_name = "fake:worker"

    def __init__(self, *, fail_with: Exception | None = None) -> None:
        self.fail_with = fail_with
        self.calls = 0

    def attempt[T: BaseModel](
        self, call: StructuredCall[T], *, mode: AttemptMode
    ) -> AttemptResult[T]:
        self.calls += 1
        if self.fail_with is not None:
            raise self.fail_with
        return AttemptResult(
            output=ANSWER,  # type: ignore[arg-type]
            input_tokens=None,
            output_tokens=None,
            raw_messages=b"[]",
        )


def gateway(model: Model) -> ModelGateway:
    return ModelGateway(model, RetryPolicy(max_attempts=1))


def queue_one(engine: Engine, firm_id: UUID, transcript: str = TRANSCRIPT) -> UUID:
    batch_id = uuid4()
    with tenant_tx(engine, firm_id) as tx:
        tx.connection.execute(text("UPDATE import_items SET state = 'done', outcome = NULL"))
        repository.insert_batch(
            tx,
            batch_id,
            "Batch",
            [
                NewItem(
                    position=0,
                    reference=None,
                    transcript=transcript,
                    fingerprint=transcript_fingerprint(transcript),
                    simhash=simhash(transcript),
                )
            ],
        )
    return batch_id


def item_state(engine: Engine, firm_id: UUID, batch_id: UUID) -> ItemState:
    with tenant_tx(engine, firm_id) as tx:
        batch = repository.get_batch(tx, batch_id)
    assert batch is not None
    return batch.items[0].state


def test_background_workers_pick_up_queued_work_and_stop_when_asked(
    app_engine: Engine, owner_engine: Engine
) -> None:
    firm = seed_firm(owner_engine)
    batch = queue_one(app_engine, firm.id)

    pool = start_workers(app_engine, gateway(Model()), count=2, idle_seconds=0.01)
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if item_state(app_engine, firm.id, batch) is ItemState.DONE:
                break
            time.sleep(0.05)
    finally:
        pool.shutdown(timeout=5)

    assert item_state(app_engine, firm.id, batch) is ItemState.DONE
    assert all(not thread.is_alive() for thread in pool.threads)


def test_a_bug_while_working_is_recorded_on_the_item_and_raised(
    app_engine: Engine, owner_engine: Engine
) -> None:
    """A bug must not leave an item leased for ever, and must not pass silently."""
    firm = seed_firm(owner_engine)
    batch = queue_one(app_engine, firm.id)
    broken = Model(fail_with=RuntimeError("a bug, not a model failure"))

    with pytest.raises(RuntimeError):
        process_next(app_engine, gateway(broken), firm.id, lease_seconds=60)

    with tenant_tx(app_engine, firm.id) as tx:
        stored = repository.get_batch(tx, batch)
    assert stored is not None
    item = stored.items[0]
    assert item.state is ItemState.FAILED
    assert item.outcome is not None and item.outcome.value == "unexpected"
    assert "RuntimeError" in (item.reason or "")
    assert "a bug, not a model failure" not in (item.reason or "")  # details stay in the log


def test_one_firms_bug_does_not_stop_another_firms_import(
    app_engine: Engine, owner_engine: Engine
) -> None:
    broken_firm = seed_firm(owner_engine, name="Broken")
    working_firm = seed_firm(owner_engine, name="Working")
    broken_batch = queue_one(app_engine, broken_firm.id, "Prospect: this one hits the bug please.")
    working_batch = queue_one(app_engine, working_firm.id)

    class OnlyOneFirmBreaks(Model):
        def attempt[T: BaseModel](
            self, call: StructuredCall[T], *, mode: AttemptMode
        ) -> AttemptResult[T]:
            if "hits the bug" in call.user_content:
                raise RuntimeError("boom")
            return super().attempt(call, mode=mode)

    worked = work_once(app_engine, gateway(OnlyOneFirmBreaks()), lease_seconds=60)

    assert worked == 2
    assert item_state(app_engine, broken_firm.id, broken_batch) is ItemState.FAILED
    assert item_state(app_engine, working_firm.id, working_batch) is ItemState.DONE


def test_a_worker_that_cannot_reach_the_queue_keeps_running(
    app_engine: Engine, owner_engine: Engine
) -> None:
    """A database hiccup must not kill the worker thread for the rest of the process."""
    firm = seed_firm(owner_engine)
    batch = queue_one(app_engine, firm.id)
    failures = threading.Semaphore(0)

    class EngineThatFailsOnce:
        """Fails the first connect, then behaves like the real engine."""

        def __init__(self, real: Engine) -> None:
            self._real = real
            self._failed = False

        def connect(self) -> object:
            if not self._failed:
                self._failed = True
                failures.release()
                raise RuntimeError("database went away")
            return self._real.connect()

        def __getattr__(self, name: str) -> object:
            return getattr(self._real, name)

    flaky = EngineThatFailsOnce(app_engine)
    pool = start_workers(flaky, gateway(Model()), count=1, idle_seconds=0.01)  # type: ignore[arg-type]
    try:
        assert failures.acquire(timeout=5), "the worker never hit the failure"
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if item_state(app_engine, firm.id, batch) is ItemState.DONE:
                break
            time.sleep(0.05)
    finally:
        pool.shutdown(timeout=5)

    assert item_state(app_engine, firm.id, batch) is ItemState.DONE


def test_starting_no_workers_starts_no_threads(app_engine: Engine) -> None:
    pool = start_workers(app_engine, gateway(Model()), count=0)

    assert pool.threads == []
    pool.shutdown()
