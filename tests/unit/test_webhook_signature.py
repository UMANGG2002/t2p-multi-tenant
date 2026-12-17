"""The HMAC signature check: verifies genuine signatures and rejects everything else."""

import hashlib
import hmac

import pytest
from hypothesis import given
from hypothesis import strategies as st

from t2p.security.webhook_signature import sign, verify

SECRET = "t2p_whk_example_secret_value"
BODY = b'{"proposal_id":"abc","event":"signed"}'


def test_a_genuine_signature_verifies() -> None:
    assert verify(BODY, sign(BODY, SECRET), SECRET)


def test_a_sha256_prefix_is_accepted() -> None:
    assert verify(BODY, "sha256=" + sign(BODY, SECRET), SECRET)


def test_an_uppercase_hex_signature_is_accepted() -> None:
    assert verify(BODY, sign(BODY, SECRET).upper(), SECRET)


@pytest.mark.parametrize(
    "header",
    [None, "", "   ", "deadbeef", "g" * 64, "0" * 63, "0" * 65, "sha256=", "sha1=" + "0" * 40],
    ids=["none", "empty", "blank", "short", "non-hex", "too-short", "too-long", "prefix-only", "wrong-algo"],
)
def test_a_malformed_signature_is_rejected(header: str | None) -> None:
    assert not verify(BODY, header, SECRET)


def test_a_signature_from_the_wrong_secret_is_rejected() -> None:
    assert not verify(BODY, sign(BODY, "another secret"), SECRET)


def test_a_signature_of_different_bytes_is_rejected() -> None:
    assert not verify(BODY + b" ", sign(BODY, SECRET), SECRET)
    assert not verify(BODY.replace(b"signed", b"declin"), sign(BODY, SECRET), SECRET)


def test_sign_matches_a_hand_computed_hmac() -> None:
    expected = hmac.new(SECRET.encode(), BODY, hashlib.sha256).hexdigest()

    assert sign(BODY, SECRET) == expected
    assert len(sign(BODY, SECRET)) == 64


@given(body=st.binary(max_size=500), secret=st.text(min_size=1, max_size=100))
def test_a_fresh_signature_always_verifies(body: bytes, secret: str) -> None:
    assert verify(body, sign(body, secret), secret)


@given(body=st.binary(max_size=200))
def test_flipping_any_body_byte_breaks_the_signature(body: bytes) -> None:
    signature = sign(body, SECRET)
    flipped = bytes([body[0] ^ 1]) + body[1:] if body else b"x"

    if flipped != body:
        assert not verify(flipped, signature, SECRET)
