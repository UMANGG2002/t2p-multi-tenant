"""Encrypting webhook secrets at rest.

Unlike an API key, a webhook secret cannot be stored as a hash: verifying a webhook means
computing an HMAC with the secret itself. So it is encrypted with AES-256-GCM under a key
from configuration (``SECRET_ENCRYPTION_KEY``), never stored in the database.

Each ciphertext is bound to its firm: the firm id is passed as associated data, so a ciphertext
copied onto another firm's row fails to decrypt instead of verifying that firm's webhooks.

Stored layout: ``version (1 byte) || nonce (12 bytes) || ciphertext and tag``. The version byte
leaves room to rotate the encryption key later.
"""

import base64
import binascii
import secrets
from typing import Final
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_VERSION: Final = b"\x01"
_NONCE_BYTES: Final = 12
_KEY_BYTES: Final = 32

WEBHOOK_SECRET_PREFIX: Final = "whsec_"  # noqa: S105 - a prefix, not a secret


class SecretBoxError(ValueError):
    """A key could not be loaded, or a ciphertext could not be decrypted."""


def generate_webhook_secret() -> str:
    return WEBHOOK_SECRET_PREFIX + secrets.token_urlsafe(32)


class SecretBox:
    def __init__(self, key: bytes) -> None:
        if len(key) != _KEY_BYTES:
            raise SecretBoxError(f"encryption key must be {_KEY_BYTES} bytes, got {len(key)}")
        self._aead = AESGCM(key)

    @classmethod
    def from_base64(cls, encoded: str) -> "SecretBox":
        try:
            key = base64.b64decode(encoded, validate=True)
        except binascii.Error as error:
            raise SecretBoxError("encryption key must be base64") from error
        return cls(key)

    def encrypt(self, plaintext: str, *, firm_id: UUID) -> bytes:
        nonce = secrets.token_bytes(_NONCE_BYTES)
        sealed = self._aead.encrypt(nonce, plaintext.encode("utf-8"), firm_id.bytes)
        return _VERSION + nonce + sealed

    def decrypt(self, stored: bytes, *, firm_id: UUID) -> str:
        if not stored.startswith(_VERSION):
            raise SecretBoxError("unknown ciphertext version")
        nonce = stored[1 : 1 + _NONCE_BYTES]
        sealed = stored[1 + _NONCE_BYTES :]
        try:
            plaintext = self._aead.decrypt(nonce, sealed, firm_id.bytes)
        except InvalidTag as error:
            raise SecretBoxError(
                "ciphertext does not belong to this firm or was altered"
            ) from error
        return plaintext.decode("utf-8")
