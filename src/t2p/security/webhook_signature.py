"""Verifying a signing provider's webhook signature.

The provider signs each delivery with the firm's webhook secret: an HMAC-SHA256 over the
**raw request body**, sent in the ``X-Signature`` header. We recompute it over the exact bytes
received and compare in constant time. Verifying the raw bytes, not a re-serialised copy,
matters: parsing and re-dumping JSON changes whitespace and key order, so the HMAC would never
match even for a genuine request.

The header value may be the bare hex digest or ``sha256=<hex>`` (a common convention); both are
accepted. Anything else, or a digest of the wrong length, fails without revealing why.
"""

import hashlib
import hmac
from typing import Final

ALGORITHM: Final = "sha256"
_PREFIX: Final = "sha256="
_DIGEST_HEX_LEN: Final = hashlib.sha256().digest_size * 2  # 64


def sign(body: bytes, secret: str) -> str:
    """The signature a correct provider would send for ``body``: lowercase hex, no prefix."""
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def verify(body: bytes, header: str | None, secret: str) -> bool:
    """Whether ``header`` is a valid signature of ``body`` under ``secret``.

    Constant-time, and tolerant of a ``sha256=`` prefix. False for a missing, malformed, or
    wrong signature, never an exception, so the caller returns one uniform rejection.
    """
    if not header:
        return False
    presented = header.strip()
    if presented.startswith(_PREFIX):
        presented = presented[len(_PREFIX) :]
    presented = presented.lower()
    if len(presented) != _DIGEST_HEX_LEN:
        return False
    expected = sign(body, secret)
    return hmac.compare_digest(presented, expected)
