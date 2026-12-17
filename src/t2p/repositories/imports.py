"""Storing batches and working through their items.

The queue is the ``import_items`` table itself: a worker takes the oldest waiting item with
``FOR UPDATE SKIP LOCKED``, so two workers never take the same one and a slow item never
blocks the rest. There is no broker to run, and a worker that dies loses nothing: its lease
runs out and another worker takes the item over.

Every lease deadline comes from ``now()`` in the database, so workers with different clocks
still agree on when a lease has run out.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Row, func, insert, or_, select, text, update

from t2p.db import TenantTx
from t2p.db.tables import import_batches, import_items, proposals
from t2p.domain.imports import (
    ImportBatch,
    ImportCounts,
    ImportItem,
    ItemState,
    Outcome,
    from_signed,
    is_near_duplicate,
    to_signed,
)

# How many recent proposals a transcript is compared against when looking for a near
# duplicate. Bounded, so one import can never turn into a scan of a firm's whole history.
NEAR_DUPLICATE_WINDOW = 500


@dataclass(frozen=True)
class NewItem:
    position: int
    reference: str | None
    transcript: str
    fingerprint: str
    simhash: int
    # Set for a file that could not be read: the item is stored already failed.
    problem: str | None = None


@dataclass(frozen=True)
class LeasedItem:
    """An item this worker owns until its lease runs out."""

    id: UUID
    batch_id: UUID
    reference: str | None
    transcript: str
    fingerprint: str
    simhash: int
    attempts: int
    forced: bool


# ---------------------------------------------------------------------------------- writing


def insert_batch(tx: TenantTx, batch_id: UUID, label: str, items: list[NewItem]) -> None:
    tx.connection.execute(
        insert(import_batches).values(
            id=batch_id, firm_id=tx.firm_id, label=label, item_count=len(items)
        )
    )
    tx.connection.execute(
        insert(import_items),
        [
            {
                "firm_id": tx.firm_id,
                "batch_id": batch_id,
                "position": item.position,
                "reference": item.reference,
                "transcript": item.transcript,
                "transcript_fingerprint": item.fingerprint,
                "transcript_simhash": to_signed(item.simhash),
                "state": (ItemState.FAILED if item.problem else ItemState.QUEUED).value,
                "outcome": Outcome.UNREADABLE_FILE.value if item.problem else None,
                "reason": item.problem,
            }
            for item in items
        ],
    )


def lease_next(tx: TenantTx, *, lease_seconds: float) -> LeasedItem | None:
    """Take the oldest waiting item, or None when this firm has nothing waiting.

    Waiting means queued, or left behind by a worker whose lease has run out. ``SKIP LOCKED``
    steps over rows another worker is taking in this same moment instead of waiting for it.
    """
    candidate = (
        select(import_items.c.id)
        .where(
            import_items.c.firm_id == tx.firm_id,
            or_(
                import_items.c.state == ItemState.QUEUED.value,
                (import_items.c.state == ItemState.WORKING.value)
                & (import_items.c.lease_expires_at < func.now()),
            ),
        )
        .order_by(import_items.c.created_at, import_items.c.position)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    deadline = text("now() + make_interval(secs => :lease_seconds)").bindparams(
        lease_seconds=lease_seconds
    )
    row = tx.connection.execute(
        update(import_items)
        .where(import_items.c.id == candidate)
        .values(
            state=ItemState.WORKING.value,
            attempts=import_items.c.attempts + 1,
            lease_expires_at=deadline,
            updated_at=func.now(),
        )
        .returning(
            import_items.c.id,
            import_items.c.batch_id,
            import_items.c.reference,
            import_items.c.transcript,
            import_items.c.transcript_fingerprint,
            import_items.c.transcript_simhash,
            import_items.c.attempts,
            import_items.c.force,
        )
    ).one_or_none()
    if row is None:
        return None
    return LeasedItem(
        id=row.id,
        batch_id=row.batch_id,
        reference=row.reference,
        transcript=row.transcript,
        fingerprint=row.transcript_fingerprint,
        simhash=from_signed(row.transcript_simhash),
        attempts=row.attempts,
        forced=row.force,
    )


def finish_item(
    tx: TenantTx,
    item_id: UUID,
    *,
    state: ItemState,
    outcome: Outcome | None = None,
    reason: str | None = None,
    proposal_id: UUID | None = None,
) -> None:
    tx.connection.execute(
        update(import_items)
        .where(import_items.c.id == item_id)
        .values(
            state=state.value,
            outcome=outcome.value if outcome else None,
            reason=reason,
            proposal_id=proposal_id,
            lease_expires_at=None,
            updated_at=func.now(),
        )
    )


def requeue_item(tx: TenantTx, item_id: UUID) -> None:
    """Put an item back on the queue, for a failure that may well pass next time."""
    tx.connection.execute(
        update(import_items)
        .where(import_items.c.id == item_id)
        .values(state=ItemState.QUEUED.value, lease_expires_at=None, updated_at=func.now())
    )


def retry_item(tx: TenantTx, item_id: UUID, *, force: bool) -> bool:
    """Queue a skipped or failed item again, clearing its outcome. False for any other state.

    An item that is done is deliberately not retryable: its proposal exists, so running it
    again could only end as a duplicate of that proposal (``ImportItem.can_be_retried`` says
    the same thing to callers).
    """
    result = tx.connection.execute(
        update(import_items)
        .where(
            import_items.c.id == item_id,
            import_items.c.state.in_([ItemState.SKIPPED.value, ItemState.FAILED.value]),
            import_items.c.outcome.is_distinct_from(Outcome.UNREADABLE_FILE.value),
        )
        .values(
            state=ItemState.QUEUED.value,
            outcome=None,
            reason=None,
            proposal_id=None,
            attempts=0,
            force=force,
            lease_expires_at=None,
            updated_at=func.now(),
        )
    )
    return result.rowcount == 1


# ---------------------------------------------------------------------------------- reading


def firms_with_queued_items(connection: Connection) -> list[UUID]:
    """Which firms have waiting items.

    The only read that crosses firms, and it returns firm ids alone: no transcripts, no
    counts, no client data (see ``firms_with_queued_imports`` in migration 0003).
    """
    return list(connection.execute(text("SELECT firms_with_queued_imports()")).scalars())


def find_near_duplicate(tx: TenantTx, value: int, *, exclude: UUID | None = None) -> UUID | None:
    """A recent proposal made from nearly the same call, if there is one."""
    query = (
        select(proposals.c.id, proposals.c.transcript_simhash)
        .where(
            proposals.c.firm_id == tx.firm_id,
            proposals.c.transcript_simhash.is_not(None),
        )
        .order_by(proposals.c.created_at.desc())
        .limit(NEAR_DUPLICATE_WINDOW)
    )
    if exclude is not None:
        query = query.where(proposals.c.id != exclude)
    for row in tx.connection.execute(query):
        if is_near_duplicate(value, from_signed(row.transcript_simhash)):
            found: UUID = row.id
            return found
    return None


def get_batch(tx: TenantTx, batch_id: UUID) -> ImportBatch | None:
    header = tx.connection.execute(
        select(import_batches).where(
            import_batches.c.firm_id == tx.firm_id, import_batches.c.id == batch_id
        )
    ).one_or_none()
    if header is None:
        return None

    items = tuple(
        _item(row)
        for row in tx.connection.execute(
            select(import_items)
            .where(import_items.c.batch_id == batch_id)
            .order_by(import_items.c.position)
        )
    )
    return ImportBatch(
        id=header.id,
        label=header.label,
        counts=ImportCounts.of(items),
        created_at=header.created_at,
        items=items,
    )


def list_batches(tx: TenantTx, *, limit: int) -> list[ImportBatch]:
    """Newest first, with counts but without the transcripts themselves."""
    counts = [
        select(func.count())
        .where(
            import_items.c.batch_id == import_batches.c.id,
            import_items.c.state == state.value,
        )
        .scalar_subquery()
        .label(state.value)
        for state in ItemState
    ]
    rows = tx.connection.execute(
        select(import_batches, *counts)
        .where(import_batches.c.firm_id == tx.firm_id)
        .order_by(import_batches.c.created_at.desc(), import_batches.c.id.desc())
        .limit(limit)
    ).all()
    return [
        ImportBatch(
            id=row.id,
            label=row.label,
            counts=ImportCounts(
                queued=row.queued,
                working=row.working,
                done=row.done,
                skipped=row.skipped,
                failed=row.failed,
            ),
            created_at=row.created_at,
        )
        for row in rows
    ]


def get_item(tx: TenantTx, batch_id: UUID, item_id: UUID) -> ImportItem | None:
    row = tx.connection.execute(
        select(import_items).where(
            import_items.c.firm_id == tx.firm_id,
            import_items.c.batch_id == batch_id,
            import_items.c.id == item_id,
        )
    ).one_or_none()
    return _item(row) if row is not None else None


def _item(row: Row[Any]) -> ImportItem:
    return ImportItem(
        id=row.id,
        position=row.position,
        reference=row.reference,
        transcript=row.transcript,
        state=ItemState(row.state),
        outcome=Outcome(row.outcome) if row.outcome else None,
        reason=row.reason,
        proposal_id=row.proposal_id,
        attempts=row.attempts,
        forced=row.force,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )
