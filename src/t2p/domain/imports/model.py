"""A batch of transcripts and what became of each one."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final, Literal
from uuid import UUID

MAX_ITEMS: Final = 500  # transcripts in one request
MAX_LABEL: Final = 200


class ItemState(StrEnum):
    QUEUED = "queued"  # waiting for a worker
    WORKING = "working"  # a worker holds a lease on it
    DONE = "done"  # a proposal was made
    SKIPPED = "skipped"  # deliberately not priced; see outcome
    FAILED = "failed"  # tried and could not; see outcome and reason

    @property
    def is_finished(self) -> bool:
        return self in (ItemState.DONE, ItemState.SKIPPED, ItemState.FAILED)


class Outcome(StrEnum):
    """Why an item was skipped, or how it failed. Stored as text: new kinds need no migration."""

    # skipped
    DUPLICATE = "duplicate"  # the very same transcript is already a proposal
    NEAR_DUPLICATE = "near_duplicate"  # almost the same call; retry with force to price it
    # failed
    UNREADABLE_FILE = "unreadable_file"  # the uploaded file has no usable text (binary, empty)
    INVALID_TRANSCRIPT = "invalid_transcript"  # empty, too long, or not text
    FEE_TABLE_EMPTY = "fee_table_empty"  # the firm has no services to price against
    MODEL_FAILED = "model_failed"  # the model could not be reached or gave nothing usable
    UNEXPECTED = "unexpected"  # a bug; the reason carries the type, never the detail

    @property
    def can_be_forced(self) -> bool:
        """Whether retrying with force would change the outcome."""
        return self is Outcome.NEAR_DUPLICATE


@dataclass(frozen=True)
class ImportItem:
    id: UUID
    position: int
    reference: str | None
    transcript: str
    state: ItemState
    outcome: Outcome | None
    reason: str | None
    proposal_id: UUID | None  # the proposal made, or the one this duplicates
    attempts: int
    forced: bool
    created_at: datetime
    updated_at: datetime

    @property
    def can_be_retried(self) -> bool:
        """Skipped and failed items, except a file with no text: only a new upload fixes that."""
        return (
            self.state in (ItemState.FAILED, ItemState.SKIPPED)
            and self.outcome is not Outcome.UNREADABLE_FILE
        )


@dataclass(frozen=True)
class ImportCounts:
    queued: int = 0
    working: int = 0
    done: int = 0
    skipped: int = 0
    failed: int = 0

    @classmethod
    def of(cls, items: Iterable[ImportItem]) -> "ImportCounts":
        counts = dict.fromkeys(ItemState, 0)
        for item in items:
            counts[item.state] += 1
        return cls(**{state.value: count for state, count in counts.items()})

    @property
    def total(self) -> int:
        return self.queued + self.working + self.done + self.skipped + self.failed

    @property
    def finished(self) -> int:
        return self.done + self.skipped + self.failed

    @property
    def is_finished(self) -> bool:
        return self.queued == 0 and self.working == 0


@dataclass(frozen=True)
class ImportBatch:
    id: UUID
    label: str
    counts: ImportCounts
    created_at: datetime
    items: tuple[ImportItem, ...] = ()

    @property
    def status(self) -> Literal["running", "finished"]:
        return "finished" if self.counts.is_finished else "running"
