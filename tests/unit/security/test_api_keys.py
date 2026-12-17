"""API key format, hashing and the cheap shape check."""

import hashlib

import pytest

from t2p.security.api_keys import (
    MAX_PRESENTED_KEY_LENGTH,
    display_prefix,
    generate_api_key,
    hash_api_key,
    looks_like_api_key,
)


def test_keys_have_the_prefix_and_256_bits_of_randomness() -> None:
    key = generate_api_key()

    assert key.startswith("t2p_")
    assert len(key) == len("t2p_") + 43  # 32 random bytes, URL-safe base64 without padding


def test_keys_are_unique() -> None:
    assert len({generate_api_key() for _ in range(1_000)}) == 1_000


def test_hash_is_sha256_of_the_key() -> None:
    key = generate_api_key()

    assert hash_api_key(key) == hashlib.sha256(key.encode()).digest()
    assert len(hash_api_key(key)) == 32


def test_display_prefix_is_short_and_reveals_too_little_to_use() -> None:
    key = generate_api_key()

    assert display_prefix(key) == key[:12]
    assert len(display_prefix(key)) < len(key)


@pytest.mark.parametrize(
    ("presented", "expected"),
    [
        (generate_api_key(), True),
        ("t2p_short", True),  # shape only; the database decides if it exists
        ("abc", False),
        ("T2P_" + "A" * 43, False),
        ("", False),
        ("t2p_" + "A" * MAX_PRESENTED_KEY_LENGTH, False),
    ],
)
def test_shape_check_refuses_obvious_non_keys(presented: str, expected: bool) -> None:
    assert looks_like_api_key(presented) is expected
