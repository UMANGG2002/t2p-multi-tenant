"""Checks on a transcript before any model sees it, and the fingerprint that identifies a call."""

import hashlib
import re
import unicodedata
from typing import Final

# Far above any sales call; stops a mistaken upload from becoming an expensive model call.
MAX_TRANSCRIPT_CHARACTERS: Final = 200_000


class InvalidTranscriptError(ValueError):
    """The transcript cannot be used: empty, too long, or not text."""


def check_transcript(text: str) -> str:
    """Return the transcript unchanged, or raise saying why it cannot be used.

    It is kept exactly as received, so evidence can be checked against the original words.
    """
    if not text.strip():
        raise InvalidTranscriptError("the transcript is empty")
    if len(text) > MAX_TRANSCRIPT_CHARACTERS:
        raise InvalidTranscriptError(
            f"the transcript has {len(text):,} characters; the limit is "
            f"{MAX_TRANSCRIPT_CHARACTERS:,}"
        )
    if "\x00" in text:
        raise InvalidTranscriptError("the transcript contains binary data")
    return text


# Characters that differ between copies of the same text without changing what was said.
_TYPOGRAPHIC: Final = str.maketrans(
    {
        "\u2018": "'",  # left single quote
        "\u2019": "'",  # right single quote / apostrophe
        "\u201c": '"',  # left double quote
        "\u201d": '"',  # right double quote
        "\u00a0": " ",  # no-break space
        "\ufeff": None,  # byte order mark
    }
)
_WHITESPACE: Final = re.compile(r"\s+")


def transcript_fingerprint(text: str) -> str:
    """SHA-256 (hex) identifying a call's transcript, the same for copies of the same call.

    Copies that differ only in line endings, spacing, Unicode normal form, curly versus straight
    quotes or a byte order mark get the same fingerprint. Any change to the words, including
    letter case, gives a different one: those may be a different call, and treating a different
    call as a duplicate would silently drop it.
    """
    normalised = unicodedata.normalize("NFC", text).translate(_TYPOGRAPHIC)
    normalised = _WHITESPACE.sub(" ", normalised).strip()
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()
