"""The loop that works through queued import items.

A worker asks which firms have waiting items, then takes items from each firm in turn. It
holds no state of its own: everything it needs is in the database, so workers can be started
and stopped freely, and two of them never do the same item (``SKIP LOCKED``).

The API process starts a few of these in the background (``start_workers``); the same loop
also runs on its own with ``python -m t2p.tools.worker`` when imports should not share the
API's resources.
"""

import logging
import random
import threading
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Engine

from t2p.llm import ModelGateway
from t2p.repositories import imports as repository
from t2p.services.imports import DEFAULT_LEASE_SECONDS, process_next

logger = logging.getLogger(__name__)

IDLE_SECONDS = 2.0  # how long to wait before asking again when there is nothing to do


def work_once(
    engine: Engine, gateway: ModelGateway, *, lease_seconds: float = DEFAULT_LEASE_SECONDS
) -> int:
    """Take one item from each firm that has work. Returns how many items were worked on.

    One item per firm per pass, rather than draining a firm before moving on, so a firm that
    imports a thousand calls cannot keep every worker to itself.
    """
    with engine.connect() as connection:
        firms = repository.firms_with_queued_items(connection)
    random.shuffle(firms)  # no firm is always first in line

    worked = 0
    for firm_id in firms:
        try:
            if process_next(engine, gateway, firm_id, lease_seconds=lease_seconds):
                worked += 1
        except Exception:
            # The service already recorded the failure on the item and logged it. Carry on
            # with the next firm rather than stopping every import over one item's bug, and
            # count it as work: the item did move on, so there may be more waiting.
            worked += 1
            logger.exception("import worker: firm %s", firm_id)
    return worked


@dataclass
class WorkerPool:
    """Background workers owned by the API process."""

    threads: list[threading.Thread]
    stop: threading.Event

    def shutdown(self, *, timeout: float = 10.0) -> None:
        self.stop.set()
        for thread in self.threads:
            thread.join(timeout=timeout)


def start_workers(
    engine: Engine,
    gateway: ModelGateway,
    *,
    count: int,
    lease_seconds: float = DEFAULT_LEASE_SECONDS,
    idle_seconds: float = IDLE_SECONDS,
) -> WorkerPool:
    stop = threading.Event()
    threads = [
        threading.Thread(
            target=_run,
            args=(engine, gateway, stop, lease_seconds, idle_seconds),
            name=f"import-worker-{number}",
            daemon=True,
        )
        for number in range(count)
    ]
    for thread in threads:
        thread.start()
    logger.info("started %d import worker(s)", count)
    return WorkerPool(threads=threads, stop=stop)


def _run(
    engine: Engine,
    gateway: ModelGateway,
    stop: threading.Event,
    lease_seconds: float,
    idle_seconds: float,
) -> None:
    while not stop.is_set():
        try:
            worked = work_once(engine, gateway, lease_seconds=lease_seconds)
        except Exception:
            # Usually the database being restarted. Wait and try again rather than dying.
            logger.exception("import worker: could not reach the queue")
            worked = 0
        if worked == 0:
            # Spread the waiting a little, so workers do not all wake at the same instant.
            stop.wait(idle_seconds * (0.5 + random.random()))


def firms_with_work(engine: Engine) -> list[UUID]:
    """Which firms have items waiting. Exposed for the status endpoint and for tests."""
    with engine.connect() as connection:
        return repository.firms_with_queued_items(connection)
