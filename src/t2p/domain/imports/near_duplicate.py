"""Spotting a call that has already been imported in a slightly different form.

The same call often arrives twice with small differences: a re-export with timestamps, a
corrected spelling, an extra "um". An exact fingerprint (``transcript_fingerprint``) misses
those, and pricing the same call twice would double a firm's revenue figures.

This uses **simhash**: a 64-bit value built so that two texts sharing most of their word
sequences differ in only a few bits. Each word 3-gram votes on every bit, weighted by how
often it occurs; the sign of each column becomes that bit. Two transcripts are near
duplicates when their simhashes differ in at most ``MAX_DISTANCE`` bits.

The trade-off: this compares against a bounded number of recent proposals (the repository
decides how many), not every proposal a firm ever made. An old call re-imported years later
is treated as new. The alternative, an index over all pairs, costs far more than it saves
for a mistake a person can undo.
"""

import hashlib
import re
import unicodedata
from typing import Final

BITS: Final = 64
SHINGLE_SIZE: Final = 3  # words per n-gram
# Up to this many differing bits counts as the same call.
#
# Chosen from measurements, not taste (tests/unit/imports/test_near_duplicate.py keeps them
# honest). On a transcript of about seventy words, re-exports of one call sit at 0 to 5 bits
# (line endings, spacing, letter case and punctuation at 0; an added filler word at 3; a
# corrected spelling or a timestamp prefix at 5), while genuinely different calls start at 10
# (the same services for another client) and rise to 26 (an unrelated call).
#
# 5 keeps a clear gap to the nearest different call. Deliberately NOT higher: a transcript
# re-rendered heavily, such as one with every speaker label stripped, lands around 14, and
# reaching that far would also swallow a different client's call at 10. Missing a duplicate
# costs a person one dismissal; merging two real calls loses a proposal and understates a
# firm's revenue. So this errs towards letting work through.
MAX_DISTANCE: Final = 5
# Below this many words, simhash is unstable (too few n-grams vote), so only an exact match
# counts. Real transcripts are far longer.
MIN_WORDS: Final = SHINGLE_SIZE + 2

_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def words(text: str) -> list[str]:
    """The text's words, lowercased, with punctuation and accents set aside.

    Accents are decomposed and then dropped, so "Hello" and "Héllo" give the same word
    rather than one word and two.
    """
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return _WORD.findall(stripped)


def simhash(text: str) -> int:
    """A 64-bit fingerprint of ``text`` that changes little when the text changes little.

    Returns 0 for a text with too few words to compare; ``is_near_duplicate`` treats 0 as
    "cannot tell" rather than as a match.
    """
    tokens = words(text)
    if len(tokens) < MIN_WORDS:
        return 0

    counts: dict[bytes, int] = {}
    for index in range(len(tokens) - SHINGLE_SIZE + 1):
        shingle = " ".join(tokens[index : index + SHINGLE_SIZE]).encode()
        digest = hashlib.blake2b(shingle, digest_size=8).digest()
        counts[digest] = counts.get(digest, 0) + 1

    columns = [0] * BITS
    for digest, count in counts.items():
        value = int.from_bytes(digest, "big")
        for bit in range(BITS):
            columns[bit] += count if value >> bit & 1 else -count

    result = 0
    for bit, total in enumerate(columns):
        if total > 0:
            result |= 1 << bit
    return result


def distance(left: int, right: int) -> int:
    """How many of the 64 bits differ."""
    return ((left ^ right) & ((1 << BITS) - 1)).bit_count()


def is_near_duplicate(left: int, right: int) -> bool:
    """True when both fingerprints are usable and close enough to be the same call."""
    if left == 0 or right == 0:
        return False
    return distance(left, right) <= MAX_DISTANCE


# PostgreSQL's bigint is signed, so a simhash with its top bit set does not fit as is.
# These two convert between the unsigned value used here and the signed one stored.


def to_signed(value: int) -> int:
    return value - (1 << BITS) if value >= 1 << (BITS - 1) else value


def from_signed(value: int) -> int:
    return value + (1 << BITS) if value < 0 else value
