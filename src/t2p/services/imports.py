"""Importing many transcripts at once, and working through them one at a time.

Creating a batch only stores the transcripts; nothing is priced yet. Workers then take one
item at a time (``process_next``), so an import of 300 calls is 300 small pieces of work
rather than one request that must not fail. Each item ends with its own outcome, so one
unusable transcript never spoils the rest of the batch.

What happens to an item:

```
lease it (short transaction; the queue is the table itself)
  the very same transcript is already a proposal?        -> skipped, duplicate
  nearly the same call as a recent proposal, not forced? -> skipped, near_duplicate
  otherwise: create the proposal (model call, outside any transaction)
    worked                 -> done, with the proposal's id
    unusable transcript    -> failed, invalid_transcript
    no fee table           -> failed, fee_table_empty
    model would not answer -> queued again, or failed after the last attempt
```
"""

import logging
from dataclasses import dataclass
from typing import Final
from uuid import UUID, uuid4

from sqlalchemy import Engine

from t2p.db import tenant_tx
from t2p.domain.extraction import InvalidTranscriptError, check_transcript, transcript_fingerprint
from t2p.domain.imports import (
    MAX_ITEMS,
    ImportBatch,
    ImportItem,
    ItemState,
    Outcome,
    simhash,
)
from t2p.llm import FailureKind, ModelCallError, ModelGateway
from t2p.repositories import imports as repository
from t2p.repositories import proposals as proposal_repository
from t2p.repositories.imports import LeasedItem, NewItem
from t2p.services.extraction import EmptyFeeTableError
from t2p.services.proposals import create_proposal

logger = logging.getLogger(__name__)

DEFAULT_LEASE_SECONDS: Final = 300.0
# How many times one item may be tried when the model is unreachable. Each attempt is
# already several retries inside the gateway, so this is about outages, not blips.
MAX_ATTEMPTS: Final = 3
# Failures worth queueing again: everything else is about this transcript or this firm's
# setup and would fail the same way next time.
_WORTH_RETRYING: Final = frozenset(
    {
        FailureKind.RATE_LIMITED,
        FailureKind.TIMEOUT,
        FailureKind.UNAVAILABLE,
        FailureKind.DEADLINE_EXCEEDED,
    }
)


class BatchNotFoundError(LookupError):
    pass


class ItemNotFoundError(LookupError):
    pass


class ItemNotFinishedError(ValueError):
    """Only a finished item can be retried; one still queued or running cannot."""


class InvalidImportError(ValueError):
    """Nothing about the request can be used, so no batch is created."""


@dataclass(frozen=True)
class TranscriptToImport:
    transcript: str
    reference: str | None = None
    problem: str | None = None  # an uploaded file with no usable text, recorded as failed


def create_import(
    engine: Engine, firm_id: UUID, label: str, transcripts: list[TranscriptToImport]
) -> ImportBatch:
    """Queue ``transcripts`` as one batch. Raises ``InvalidImportError`` for an empty or
    oversized request; a transcript that cannot be used is queued and fails as its own item,
    so the caller sees which one it was."""
    if not transcripts:
        raise InvalidImportError("give at least one transcript")
    if len(transcripts) > MAX_ITEMS:
        raise InvalidImportError(f"at most {MAX_ITEMS} transcripts in one import")

    batch_id = uuid4()
    items = [
        NewItem(
            position=position,
            reference=entry.reference,
            transcript=entry.transcript,
            fingerprint=transcript_fingerprint(entry.transcript),
            simhash=simhash(entry.transcript),
            problem=entry.problem,
        )
        for position, entry in enumerate(transcripts)
    ]
    with tenant_tx(engine, firm_id) as tx:
        repository.insert_batch(tx, batch_id, label, items)
        batch = repository.get_batch(tx, batch_id)
    assert batch is not None  # just written in the same transaction
    return batch


def get_batch(engine: Engine, firm_id: UUID, batch_id: UUID) -> ImportBatch:
    with tenant_tx(engine, firm_id) as tx:
        batch = repository.get_batch(tx, batch_id)
    if batch is None:
        raise BatchNotFoundError(f"no import {batch_id}")
    return batch


def list_batches(engine: Engine, firm_id: UUID, *, limit: int) -> list[ImportBatch]:
    with tenant_tx(engine, firm_id) as tx:
        return repository.list_batches(tx, limit=limit)


def retry_item(
    engine: Engine, firm_id: UUID, batch_id: UUID, item_id: UUID, *, force: bool
) -> ImportItem:
    """Queue a finished item again. ``force`` prices it even if it looks like a near
    duplicate of an earlier call."""
    with tenant_tx(engine, firm_id) as tx:
        if repository.get_batch(tx, batch_id) is None:
            raise BatchNotFoundError(f"no import {batch_id}")
        if repository.get_item(tx, batch_id, item_id) is None:
            raise ItemNotFoundError(f"no item {item_id} in import {batch_id}")
        if not repository.retry_item(tx, item_id, force=force):
            raise ItemNotFinishedError(
                "only a skipped or failed item can be retried, and not a file with no text"
            )
        queued = repository.get_item(tx, batch_id, item_id)
    assert queued is not None
    return queued


# ---------------------------------------------------------------------------------- the worker


def process_next(
    engine: Engine,
    gateway: ModelGateway,
    firm_id: UUID,
    *,
    lease_seconds: float = DEFAULT_LEASE_SECONDS,
) -> bool:
    """Take one waiting item of this firm and see it through. False when there was none.

    Never raises for a bad transcript or an unreachable model: those become the item's
    outcome. A genuine bug is recorded on the item as ``unexpected`` and re-raised, so the
    item is not left leased and the bug is not swallowed.
    """
    with tenant_tx(engine, firm_id) as tx:
        leased = repository.lease_next(tx, lease_seconds=lease_seconds)
    if leased is None:
        return False

    try:
        state, outcome, reason, proposal_id = _work(engine, gateway, firm_id, leased)
    except Exception as error:  # a bug, not a usable outcome
        _finish(
            engine,
            firm_id,
            leased.id,
            ItemState.FAILED,
            Outcome.UNEXPECTED,
            f"unexpected {type(error).__name__}; see the server log",
            None,
        )
        logger.exception("import item %s failed unexpectedly", leased.id)
        raise

    if state is None:  # put back for another attempt
        with tenant_tx(engine, firm_id) as tx:
            repository.requeue_item(tx, leased.id)
        return True

    _finish(engine, firm_id, leased.id, state, outcome, reason, proposal_id)
    return True


def _work(
    engine: Engine, gateway: ModelGateway, firm_id: UUID, item: LeasedItem
) -> tuple[ItemState | None, Outcome | None, str | None, UUID | None]:
    """What should become of this item. ``None`` as the state means "try again later"."""
    try:
        check_transcript(item.transcript)
    except InvalidTranscriptError as error:
        return ItemState.FAILED, Outcome.INVALID_TRANSCRIPT, str(error), None

    with tenant_tx(engine, firm_id) as tx:
        same = proposal_repository.find_id_by_fingerprint(tx, item.fingerprint)
        # An exact duplicate is a near duplicate too, so it must be recognised first;
        # otherwise every repeat would be offered a force that changes nothing.
        near = (
            None
            if same is not None or item.forced
            else repository.find_near_duplicate(tx, item.simhash)
        )
    if same is not None:
        return (
            ItemState.SKIPPED,
            Outcome.DUPLICATE,
            "this exact call is already a proposal",
            same,
        )
    if near is not None:
        return (
            ItemState.SKIPPED,
            Outcome.NEAR_DUPLICATE,
            "almost the same call as an earlier proposal; retry with force to price it",
            near,
        )

    try:
        result = create_proposal(engine, gateway, firm_id, item.transcript)
    except EmptyFeeTableError as error:
        return ItemState.FAILED, Outcome.FEE_TABLE_EMPTY, str(error), None
    except ModelCallError as error:
        if error.kind in _WORTH_RETRYING and item.attempts < MAX_ATTEMPTS:
            logger.warning("import item %s: %s; queued again", item.id, error.kind.value)
            return None, None, None, None
        return (
            ItemState.FAILED,
            Outcome.MODEL_FAILED,
            f"the model call failed ({error.kind.value}) after {item.attempts} attempt(s)",
            None,
        )

    if not result.created:
        return (
            ItemState.SKIPPED,
            Outcome.DUPLICATE,
            "this exact call is already a proposal",
            result.proposal.id,
        )
    return ItemState.DONE, None, None, result.proposal.id


def _finish(
    engine: Engine,
    firm_id: UUID,
    item_id: UUID,
    state: ItemState,
    outcome: Outcome | None,
    reason: str | None,
    proposal_id: UUID | None,
) -> None:
    with tenant_tx(engine, firm_id) as tx:
        repository.finish_item(
            tx, item_id, state=state, outcome=outcome, reason=reason, proposal_id=proposal_id
        )
