"""Webhook secret encryption: round trip, firm binding and tamper detection."""

import base64
from uuid import uuid4

import pytest

from t2p.security.secret_box import SecretBox, SecretBoxError, generate_webhook_secret

KEY = bytes(range(32))


@pytest.fixture
def box() -> SecretBox:
    return SecretBox(KEY)


def test_round_trip(box: SecretBox) -> None:
    firm_id, secret = uuid4(), generate_webhook_secret()

    assert box.decrypt(box.encrypt(secret, firm_id=firm_id), firm_id=firm_id) == secret


def test_each_encryption_uses_a_fresh_nonce(box: SecretBox) -> None:
    firm_id = uuid4()

    assert box.encrypt("same", firm_id=firm_id) != box.encrypt("same", firm_id=firm_id)


def test_ciphertext_cannot_be_used_for_another_firm(box: SecretBox) -> None:
    stored = box.encrypt("whsec_x", firm_id=uuid4())

    with pytest.raises(SecretBoxError, match="does not belong to this firm"):
        box.decrypt(stored, firm_id=uuid4())


def test_altered_ciphertext_is_rejected(box: SecretBox) -> None:
    firm_id = uuid4()
    stored = bytearray(box.encrypt("whsec_x", firm_id=firm_id))
    stored[-1] ^= 0x01

    with pytest.raises(SecretBoxError):
        box.decrypt(bytes(stored), firm_id=firm_id)


def test_a_different_key_cannot_decrypt(box: SecretBox) -> None:
    firm_id = uuid4()
    stored = box.encrypt("whsec_x", firm_id=firm_id)

    with pytest.raises(SecretBoxError):
        SecretBox(bytes(32)).decrypt(stored, firm_id=firm_id)


def test_unknown_version_is_rejected(box: SecretBox) -> None:
    firm_id = uuid4()
    stored = b"\x02" + box.encrypt("whsec_x", firm_id=firm_id)[1:]

    with pytest.raises(SecretBoxError, match="unknown ciphertext version"):
        box.decrypt(stored, firm_id=firm_id)


def test_key_from_base64() -> None:
    box = SecretBox.from_base64(base64.b64encode(KEY).decode())
    firm_id = uuid4()

    assert box.decrypt(SecretBox(KEY).encrypt("s", firm_id=firm_id), firm_id=firm_id) == "s"


@pytest.mark.parametrize(
    ("encoded", "message"),
    [
        ("not base64!", "must be base64"),
        (base64.b64encode(b"short").decode(), "must be 32 bytes"),
    ],
)
def test_bad_keys_are_refused_at_startup(encoded: str, message: str) -> None:
    with pytest.raises(SecretBoxError, match=message):
        SecretBox.from_base64(encoded)


def test_webhook_secrets_are_prefixed_and_unique() -> None:
    secrets = {generate_webhook_secret() for _ in range(1_000)}

    assert len(secrets) == 1_000
    assert all(secret.startswith("whsec_") for secret in secrets)
