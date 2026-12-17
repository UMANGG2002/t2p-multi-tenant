"""Counts, states and what a batch's status follows from."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from t2p.domain.imports import ImportBatch, ImportCounts, ImportItem, ItemState, Outcome

NOW = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)


def item(state: ItemState, outcome: Outcome | None = None) -> ImportItem:
    return ImportItem(
        id=uuid4(),
        position=0,
        reference=None,
        transcript="t",
        state=state,
        outcome=outcome,
        reason=None,
        proposal_id=None,
        attempts=1,
        forced=False,
        created_at=NOW,
        updated_at=NOW,
    )


def batch(*items: ImportItem) -> ImportBatch:
    return ImportBatch(
        id=uuid4(), label="October", counts=ImportCounts.of(items), created_at=NOW, items=items
    )


@pytest.mark.parametrize(
    ("states", "status"),
    [
        ([ItemState.QUEUED], "running"),
        ([ItemState.WORKING], "running"),
        ([ItemState.DONE, ItemState.QUEUED], "running"),
        ([ItemState.DONE], "finished"),
        ([ItemState.DONE, ItemState.SKIPPED, ItemState.FAILED], "finished"),
        ([], "finished"),
    ],
)
def test_a_batch_is_running_until_nothing_is_queued_or_being_worked_on(
    states: list[ItemState], status: str
) -> None:
    assert batch(*(item(state) for state in states)).status == status


def test_counts_add_up() -> None:
    counts = ImportCounts.of(
        [
            item(ItemState.QUEUED),
            item(ItemState.DONE),
            item(ItemState.DONE),
            item(ItemState.SKIPPED, Outcome.DUPLICATE),
            item(ItemState.FAILED, Outcome.MODEL_FAILED),
        ]
    )

    assert (counts.queued, counts.done, counts.skipped, counts.failed) == (1, 2, 1, 1)
    assert counts.total == 5
    assert counts.finished == 4
    assert not counts.is_finished


@pytest.mark.parametrize(
    ("state", "finished"),
    [
        (ItemState.QUEUED, False),
        (ItemState.WORKING, False),
        (ItemState.DONE, True),
        (ItemState.SKIPPED, True),
        (ItemState.FAILED, True),
    ],
)
def test_which_states_count_as_finished(state: ItemState, finished: bool) -> None:
    assert state.is_finished is finished


@pytest.mark.parametrize(
    ("state", "retryable"),
    [
        (ItemState.QUEUED, False),
        (ItemState.WORKING, False),
        (ItemState.DONE, False),  # its proposal exists; running it again could only duplicate
        (ItemState.SKIPPED, True),
        (ItemState.FAILED, True),
    ],
)
def test_only_a_skipped_or_failed_item_can_be_retried(state: ItemState, retryable: bool) -> None:
    assert item(state).can_be_retried is retryable


@pytest.mark.parametrize(
    ("outcome", "forceable"),
    [
        (Outcome.NEAR_DUPLICATE, True),
        (Outcome.DUPLICATE, False),
        (Outcome.INVALID_TRANSCRIPT, False),
        (Outcome.FEE_TABLE_EMPTY, False),
        (Outcome.MODEL_FAILED, False),
        (Outcome.UNEXPECTED, False),
    ],
)
def test_only_a_near_duplicate_is_worth_forcing(outcome: Outcome, forceable: bool) -> None:
    """Forcing anything else would hit the very same wall again."""
    assert outcome.can_be_forced is forceable
