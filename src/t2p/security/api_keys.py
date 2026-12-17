"""API keys: generated once, shown once, stored only as a SHA-256 hash.

A key looks like ``t2p_`` followed by 43 URL-safe characters (256 random bits). The prefix makes
a leaked key easy to recognise in logs and for secret scanners.

SHA-256 is enough here. Slow hashes (bcrypt, argon2) protect guessable passwords; a 256-bit
random key cannot be guessed, and a slow hash would only add latency to every request.
"""

import hashlib
import secrets
from typing import Final

API_KEY_PREFIX: Final = "t2p_"
_RANDOM_BYTES: Final = 32
_DISPLAY_PREFIX_LENGTH: Final = 12
# Anything longer is not one of our keys; refuse it before hashing.
MAX_PRESENTED_KEY_LENGTH: Final = 128


def generate_api_key() -> str:
    return API_KEY_PREFIX + secrets.token_urlsafe(_RANDOM_BYTES)


def hash_api_key(key: str) -> bytes:
    """The 32-byte value stored and looked up. The key itself is never stored."""
    return hashlib.sha256(key.encode("utf-8")).digest()


def display_prefix(key: str) -> str:
    """The first characters of a key, safe to store and show so a firm can tell keys apart."""
    return key[:_DISPLAY_PREFIX_LENGTH]


def looks_like_api_key(presented: str) -> bool:
    """Cheap shape check, so obviously wrong input is refused without a database round trip."""
    return presented.startswith(API_KEY_PREFIX) and len(presented) <= MAX_PRESENTED_KEY_LENGTH
