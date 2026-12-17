"""Is a piece of evidence really in the transcript?

The model is asked to copy a sentence word for word. Evidence that cannot be found means the
model invented or misread something, so the item goes to a person instead of the proposal.

Matching ignores what copying commonly changes without changing meaning: letter case, curly
versus straight quotes, punctuation, spacing, a dropped speaker label, and "..." joining two
parts. Rewording is not accepted, and a near-match must contain every number the evidence
mentions: quantities come from numbers, so "six K-1s" is never accepted for "five K-1s".

Near-matches are compared against a few neighbouring sentences at a time, never the whole
transcript, so common words ("I", "my", "the") scattered across a call cannot be stitched into
a sentence nobody said.
"""

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Final

# Share of the evidence's words that must appear, in order, within neighbouring sentences.
# Allows a dropped or changed word in a long sentence; rejects paraphrase.
MIN_COVERAGE: Final = 0.9
# Evidence may span this many consecutive transcript sentences.
MAX_SENTENCES_PER_MATCH: Final = 3

_NUMBER_WORDS: Final = frozenset(
    [
        "zero",
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
        "eleven",
        "twelve",
        "thirteen",
        "fourteen",
        "fifteen",
        "sixteen",
        "seventeen",
        "eighteen",
        "nineteen",
        "twenty",
        "thirty",
        "forty",
        "fifty",
        "sixty",
        "seventy",
        "eighty",
        "ninety",
        "hundred",
        "thousand",
        "once",
        "twice",
        "half",
        "monthly",
        "quarterly",
        "annually",
        "yearly",
        "weekly",
    ]
)

_ELLIPSIS = re.compile(r"\.\.\.|…")
_SENTENCE_END = re.compile(r"(?<=[.?!])\s+|\n+")
_NOT_A_WORD = re.compile(r"[^\w]+")


def words(text: str) -> list[str]:
    """Lower-case words with punctuation removed and Unicode forms unified."""
    normalised = unicodedata.normalize("NFKC", text).casefold()
    normalised = normalised.replace("’", "'").replace("‘", "'")  # noqa: RUF001
    normalised = normalised.replace("'", "")  # "it's" and "its" both become "its"
    return [word for word in _NOT_A_WORD.split(normalised) if word]


def is_grounded(evidence: str, transcript: str) -> bool:
    fragments = [words(part) for part in _ELLIPSIS.split(evidence)]
    fragments = [fragment for fragment in fragments if fragment]
    if not fragments:
        return False
    transcript_words = words(transcript)
    windows = _sentence_windows(transcript)
    return all(
        _contains(transcript_words, fragment) or _nearly_in_a_window(fragment, windows)
        for fragment in fragments
    )


def _sentence_windows(transcript: str) -> list[list[str]]:
    sentences = [words(sentence) for sentence in _SENTENCE_END.split(transcript)]
    sentences = [sentence for sentence in sentences if sentence]
    windows: list[list[str]] = []
    for start in range(len(sentences)):
        for size in range(1, MAX_SENTENCES_PER_MATCH + 1):
            if start + size <= len(sentences):
                windows.append(
                    [word for sentence in sentences[start : start + size] for word in sentence]
                )
    return windows


def _nearly_in_a_window(fragment: list[str], windows: list[list[str]]) -> bool:
    numbers = _numbers(fragment)
    for window in windows:
        if not numbers <= _numbers(window):
            continue
        matcher = SequenceMatcher(a=fragment, b=window, autojunk=False)
        matched = sum(block.size for block in matcher.get_matching_blocks())
        if matched / len(fragment) >= MIN_COVERAGE:
            return True
    return False


def _numbers(words_: list[str]) -> set[str]:
    """Numbers mentioned, by their digits ("1s" in "K-1s" is 1) or as number words."""
    found: set[str] = set()
    for word in words_:
        digits = "".join(char for char in word if char.isdigit())
        if digits:
            found.add(digits)
        elif word in _NUMBER_WORDS:
            found.add(word)
    return found


def _contains(haystack: list[str], needle: list[str]) -> bool:
    width = len(needle)
    return any(
        haystack[start : start + width] == needle for start in range(len(haystack) - width + 1)
    )
