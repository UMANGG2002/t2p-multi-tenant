"""Near-duplicate detection: close enough for a re-export, far enough for a different call."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from t2p.domain.imports import distance, from_signed, is_near_duplicate, simhash, to_signed
from t2p.domain.imports.near_duplicate import BITS, MAX_DISTANCE, MIN_WORDS, words

CALL = (
    "Advisor: Thanks for making the time today, Pat.\n"
    "Pat Doe: Happy to. I need my personal return done again this year.\n"
    "Advisor: Same as last year, or has anything changed?\n"
    "Pat Doe: I picked up five K-1s from the partnerships I invested in.\n"
    "Advisor: Good to know. Anything on the bookkeeping side?\n"
    "Pat Doe: Not for now. Could you do something on the price?"
)

ANOTHER_CALL = (
    "Advisor: Morning Sam, let us talk about the business.\n"
    "Sam Reed: We need monthly bookkeeping and the payroll filings handled.\n"
    "Advisor: How many employees these days?\n"
    "Sam Reed: Twelve, and we are hiring two more in the spring.\n"
    "Advisor: I will put together a quote for the year."
)


def changed(text: str, **replacements: str) -> str:
    for old, new in replacements.items():
        text = text.replace(old.replace("_", " "), new)
    return text


# ---------------------------------------------------------------------------------- the same call


@pytest.mark.parametrize(
    ("description", "variant"),
    [
        ("line endings", CALL.replace("\n", "\r\n")),
        ("extra spacing", CALL.replace(" ", "  ")),
        ("curly quotes", CALL.replace("'", "\u2019").replace("K-1s", "K\u20111s")),
        ("letter case", CALL.upper()),
        ("punctuation", CALL.replace(".", "...").replace(",", "")),
        ("one filler word", CALL.replace("Happy to.", "Happy to, um.")),
        ("a corrected spelling", CALL.replace("invested", "invsted")),
        ("a timestamp prefix", "[09:02] " + CALL),
    ],
)
def test_a_re_export_of_the_same_call_is_a_near_duplicate(description: str, variant: str) -> None:
    gap = distance(simhash(CALL), simhash(variant))

    assert is_near_duplicate(simhash(CALL), simhash(variant)), f"{description}: {gap} bits apart"


def test_a_heavily_re_rendered_transcript_is_deliberately_let_through() -> None:
    """The limit of this approach, written down on purpose.

    A transcript with every speaker label stripped is the same call, but it lands further
    away than a different client's call does (see the margin test below). Reaching that far
    would merge two real calls, which costs a firm a proposal; letting this one through
    costs a person one extra proposal they can delete. So it is let through.
    """
    stripped = CALL.replace("Advisor: ", "").replace("Pat Doe: ", "")

    assert distance(simhash(CALL), simhash(stripped)) > MAX_DISTANCE
    assert not is_near_duplicate(simhash(CALL), simhash(stripped))


def test_the_very_same_text_is_zero_bits_apart() -> None:
    assert distance(simhash(CALL), simhash(CALL)) == 0


# ---------------------------------------------------------------------------------- different calls


@pytest.mark.parametrize(
    ("description", "other"),
    [
        ("a different client and services", ANOTHER_CALL),
        ("the same services, another client", changed(CALL, Pat_Doe="Jamie Fox", Pat="Jamie")),
        (
            "another quantity",
            CALL.replace("five K-1s", "fifteen K-1s").replace(
                "Could you do something on the price?", "Also, I sold a rental property."
            ),
        ),
        ("a longer call with more asked for", CALL + "\n" + ANOTHER_CALL),
    ],
)
def test_a_different_call_is_not_a_near_duplicate(description: str, other: str) -> None:
    gap = distance(simhash(CALL), simhash(other))

    assert not is_near_duplicate(simhash(CALL), simhash(other)), f"{description}: {gap} bits"


def test_a_very_short_text_is_never_matched() -> None:
    """Too few word groups vote, so the fingerprint says nothing: refuse to guess."""
    assert simhash("one two") == 0
    assert not is_near_duplicate(simhash("one two"), simhash("one two"))
    assert not is_near_duplicate(0, simhash(CALL))


def test_the_threshold_keeps_a_clear_margin_between_the_two_groups() -> None:
    """The threshold is picked from these numbers; if a change narrows the gap, this fails."""
    same_call = [
        CALL.replace("Happy to.", "Happy to, um."),
        CALL.replace("invested", "invsted"),
        "[09:02] " + CALL,
        CALL.upper(),
    ]
    different_calls = [
        ANOTHER_CALL,
        changed(CALL, Pat_Doe="Jamie Fox", Pat="Jamie"),
        CALL.replace("five K-1s", "fifteen K-1s").replace(
            "Could you do something on the price?", "Also, I sold a rental property."
        ),
    ]
    furthest_same = max(distance(simhash(CALL), simhash(text)) for text in same_call)
    nearest_different = min(distance(simhash(CALL), simhash(text)) for text in different_calls)

    assert furthest_same <= MAX_DISTANCE < nearest_different
    assert nearest_different - furthest_same >= 4, "the two groups are no longer clearly apart"


def test_the_threshold_is_what_the_comparison_uses() -> None:
    flipped = 0
    for bit in range(MAX_DISTANCE):
        flipped ^= 1 << bit
    almost = simhash(CALL) ^ flipped  # exactly MAX_DISTANCE bits away
    too_far = almost ^ (1 << MAX_DISTANCE)

    assert distance(simhash(CALL), almost) == MAX_DISTANCE
    assert is_near_duplicate(simhash(CALL), almost)
    assert not is_near_duplicate(simhash(CALL), too_far)


# ---------------------------------------------------------------------------------- properties


@given(st.text(min_size=1, max_size=400))
def test_a_fingerprint_always_fits_in_64_bits(text: str) -> None:
    value = simhash(text)

    assert 0 <= value < 1 << BITS


@given(st.text(min_size=1, max_size=400))
def test_the_same_text_always_gives_the_same_fingerprint(text: str) -> None:
    assert simhash(text) == simhash(text)


@given(st.integers(min_value=0, max_value=(1 << BITS) - 1))
def test_storing_and_reading_a_fingerprint_round_trips(value: int) -> None:
    """PostgreSQL's bigint is signed, so the top bit has to survive the trip."""
    stored = to_signed(value)

    assert -(1 << (BITS - 1)) <= stored < 1 << (BITS - 1)
    assert from_signed(stored) == value


@given(
    left=st.integers(min_value=0, max_value=(1 << BITS) - 1),
    right=st.integers(min_value=0, max_value=(1 << BITS) - 1),
)
def test_distance_is_symmetric_and_bounded(left: int, right: int) -> None:
    assert distance(left, right) == distance(right, left)
    assert 0 <= distance(left, right) <= BITS


def test_words_sets_aside_punctuation_accents_and_case() -> None:
    assert words("Héllo, world -- it's 2026!") == ["hello", "world", "it", "s", "2026"]
    assert words("Héllo") == words("Hello")  # an accent is not a word break
    assert len(words("a b")) < MIN_WORDS
