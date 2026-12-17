"""The queue itself: leases, concurrent workers, takeover, and the cross-firm dispatcher.

These go through the repository and worker rather than the API, because what matters here is
what two workers do at the same instant.
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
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
from t2p.workers.imports import firms_with_work, work_once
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


def queue(engine: Engine, firm_id: UUID, transcripts: list[str], label: str = "Batch") -> UUID:
    batch_id = uuid4()
    items = [
        NewItem(
            position=position,
            reference=None,
            transcript=transcript,
            fingerprint=transcript_fingerprint(transcript),
            simhash=simhash(transcript),
        )
        for position, transcript in enumerate(transcripts)
    ]
    with tenant_tx(engine, firm_id) as tx:
        repository.insert_batch(tx, batch_id, label, items)
    return batch_id


def clear_queue(engine: Engine, firm_id: UUID) -> None:
    """Finish whatever the firm already had queued, so a test starts from an empty queue."""
    with tenant_tx(engine, firm_id) as tx:
        tx.connection.execute(text("UPDATE import_items SET state = 'done', outcome = NULL"))


def states(engine: Engine, firm_id: UUID, batch_id: UUID) -> list[ItemState]:
    with tenant_tx(engine, firm_id) as tx:
        batch = repository.get_batch(tx, batch_id)
    assert batch is not None
    return [item.state for item in batch.items]


class SlowModel:
    """Takes its time answering, so several workers hold leases at the same moment."""

    model_name = "fake:slow"

    def __init__(self, delay: float = 0.05) -> None:
        self.delay = delay
        self.seen: list[str] = []
        self._lock = threading.Lock()

    def attempt[T: BaseModel](
        self, call: StructuredCall[T], *, mode: AttemptMode
    ) -> AttemptResult[T]:
        transcript = call.user_content.split("<transcript>\n", 1)[1].rsplit("\n</transcript>", 1)[0]
        with self._lock:
            self.seen.append(transcript)
        time.sleep(self.delay)
        return AttemptResult(
            output=ANSWER,  # type: ignore[arg-type]
            input_tokens=None,
            output_tokens=None,
            raw_messages=b"[]",
        )


# ---------------------------------------------------------------------------------- leasing


def test_leasing_takes_the_oldest_item_and_marks_it_working(
    app_engine: Engine, owner_engine: Engine
) -> None:
    firm = seed_firm(owner_engine)
    clear_queue(app_engine, firm.id)  # the seeded firm starts with a queued item of its own
    batch = queue(app_engine, firm.id, ["first call here please", "second call here please"])

    with tenant_tx(app_engine, firm.id) as tx:
        leased = repository.lease_next(tx, lease_seconds=60)

    assert leased is not None
    assert leased.transcript == "first call here please"
    assert leased.attempts == 1
    assert states(app_engine, firm.id, batch) == [ItemState.WORKING, ItemState.QUEUED]


def test_an_item_being_worked_on_is_not_leased_again(
    app_engine: Engine, owner_engine: Engine
) -> None:
    firm = seed_firm(owner_engine)
    clear_queue(app_engine, firm.id)
    queue(app_engine, firm.id, ["only one call in this batch"])

    leased = []
    for _ in range(5):
        with tenant_tx(app_engine, firm.id) as tx:
            leased.append(repository.lease_next(tx, lease_seconds=300))

    taken = [item.id for item in leased if item is not None]
    assert len(taken) == len(set(taken))  # never the same item twice


def test_an_expired_lease_is_taken_over(app_engine: Engine, owner_engine: Engine) -> None:
    firm = seed_firm(owner_engine)
    clear_queue(app_engine, firm.id)
    queue(app_engine, firm.id, ["a call that a worker abandoned halfway"])
    with tenant_tx(app_engine, firm.id) as tx:
        first = repository.lease_next(tx, lease_seconds=-1)  # already expired: worker died
    assert first is not None

    with tenant_tx(app_engine, firm.id) as tx:
        again = repository.lease_next(tx, lease_seconds=60)

    assert again is not None
    assert again.id == first.id
    assert again.attempts == 2  # the second attempt at the same item


def test_a_live_lease_is_left_alone(app_engine: Engine, owner_engine: Engine) -> None:
    firm = seed_firm(owner_engine)
    with tenant_tx(app_engine, firm.id) as tx:
        held = repository.lease_next(tx, lease_seconds=300)
    assert held is not None

    with tenant_tx(app_engine, firm.id) as tx:
        other = repository.lease_next(tx, lease_seconds=300)

    assert other is None or other.id != held.id


def test_nothing_to_lease_returns_none(app_engine: Engine, owner_engine: Engine) -> None:
    firm = seed_firm(owner_engine)
    clear_queue(app_engine, firm.id)

    with tenant_tx(app_engine, firm.id) as tx:
        assert repository.lease_next(tx, lease_seconds=60) is None


# ---------------------------------------------------------------------------------- concurrency


def test_several_workers_never_price_the_same_call_twice(
    app_engine: Engine, owner_engine: Engine
) -> None:
    firm = seed_firm(owner_engine)
    clear_queue(app_engine, firm.id)
    calls = [f"Prospect number {n}: I would like one A, please, nothing else." for n in range(6)]
    batch = queue(app_engine, firm.id, calls)

    model = SlowModel()
    gateway = ModelGateway(model, RetryPolicy(max_attempts=1))

    def worker() -> None:
        for _ in range(3):
            process_next(app_engine, gateway, firm.id, lease_seconds=60)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: worker(), range(4)))

    assert len(model.seen) == len(set(model.seen))  # each transcript read at most once
    with owner_engine.connect() as connection:
        proposals = connection.execute(
            text("SELECT count(*), count(DISTINCT transcript) FROM proposals")
        ).one()
    assert proposals[0] == proposals[1]  # no transcript priced twice
    assert ItemState.WORKING not in states(app_engine, firm.id, batch)


# ---------------------------------------------------------------------------------- dispatcher


def test_the_dispatcher_lists_firms_with_waiting_work_and_nothing_else(
    app_engine: Engine, owner_engine: Engine
) -> None:
    waiting = seed_firm(owner_engine, name="Waiting")
    finished = seed_firm(owner_engine, name="Finished")
    clear_queue(app_engine, finished.id)

    firms = firms_with_work(app_engine)

    assert waiting.id in firms
    assert finished.id not in firms


def test_the_dispatcher_sees_an_expired_lease_as_waiting_work(
    app_engine: Engine, owner_engine: Engine
) -> None:
    firm = seed_firm(owner_engine)
    with tenant_tx(app_engine, firm.id) as tx:
        repository.lease_next(tx, lease_seconds=-1)

    assert firm.id in firms_with_work(app_engine)


def test_a_worker_pass_takes_one_item_from_each_firm_that_has_work(
    app_engine: Engine, owner_engine: Engine
) -> None:
    first = seed_firm(owner_engine, name="First")
    second = seed_firm(owner_engine, name="Second")
    for firm in (first, second):
        clear_queue(app_engine, firm.id)
        queue(app_engine, firm.id, ["one more call for this firm please", "and another one"])

    worked = work_once(app_engine, ModelGateway(SlowModel(delay=0), RetryPolicy(max_attempts=1)))

    assert worked == 2  # one item each, not one firm drained first
