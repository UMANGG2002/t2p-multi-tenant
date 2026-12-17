"""The list cursor: opaque to callers, and only cursors this API issued are accepted."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from t2p.repositories.proposals import Cursor


def test_a_cursor_round_trips() -> None:
    cursor = Cursor(datetime(2026, 12, 17, 9, 0, 0, 123456, tzinfo=UTC), uuid4())

    assert Cursor.decode(cursor.encode()) == cursor


@pytest.mark.parametrize(
    "value",
    [
        "",
        "!!!",
        Cursor(datetime(2026, 1, 1, tzinfo=UTC), uuid4()).encode()[:-4],
        "MjAyNi0wMS0wMVQwMDowMDowMHxub3QtYS11dWlk",  # valid time, bad id
        "MjAyNi0wMS0wMVQwMDowMDowMHw0ZTk4ZjBkMi0wMDAwLTQwMDAtODAwMC0wMDAwMDAwMDAwMDA",  # no zone
        "/w",  # not UTF-8
    ],
    ids=["empty", "not-base64", "truncated", "bad-id", "naive-time", "not-utf8"],
)
def test_anything_else_is_refused(value: str) -> None:
    with pytest.raises(ValueError, match="not a valid cursor"):
        Cursor.decode(value)
