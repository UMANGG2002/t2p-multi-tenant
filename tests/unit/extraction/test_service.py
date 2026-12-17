"""The extraction service: what it sends to the model, and what it refuses before calling."""

import pytest

from t2p.domain.extraction import (
    INSTRUCTIONS,
    MAX_TRANSCRIPT_CHARACTERS,
    PROMPT_VERSION,
    InvalidTranscriptError,
    ModelExtraction,
    build_user_content,
)
from t2p.domain.fee_table import parse_fee_table
from t2p.llm import FailureKind, ModelCallError, ModelGateway, RetryPolicy
from t2p.services.extraction import EmptyFeeTableError, extract
from tests.fakes import ScriptedBackend

TABLE = parse_fee_table(
    [{"code": "RET", "name": "Personal return", "unit_price": 100, "rule": "per_unit"}]
)
TRANSCRIPT = "Prospect: Just my personal return, please."
ANSWER = ModelExtraction.model_validate(
    {
        "client_name": "Pat",
        "line_items": [{"code": "RET", "quantity": 1, "evidence": "Just my personal return"}],
        "review_items": [],
    }
)


def gateway(backend: ScriptedBackend) -> ModelGateway:
    return ModelGateway(backend, RetryPolicy(max_attempts=1))


def test_the_model_gets_the_instructions_catalogue_and_transcript() -> None:
    backend = ScriptedBackend([ANSWER])

    extract(gateway(backend), TABLE, TRANSCRIPT)

    ((_, call),) = backend.calls
    assert call.instructions == INSTRUCTIONS
    assert call.user_content == build_user_content(TABLE, TRANSCRIPT)
    assert call.output_type is ModelExtraction


def test_the_result_keeps_what_the_model_said_and_how_it_was_asked() -> None:
    result = extract(gateway(ScriptedBackend([ANSWER])), TABLE, TRANSCRIPT)

    assert result.raw_output == ANSWER
    assert result.prompt_version == PROMPT_VERSION
    assert result.metadata.attempts == 1
    assert [line.row.code for line in result.reconciled.lines] == ["RET"]


def test_an_empty_fee_table_is_refused_without_calling_the_model() -> None:
    backend = ScriptedBackend([ANSWER])

    with pytest.raises(EmptyFeeTableError):
        extract(gateway(backend), parse_fee_table([]), TRANSCRIPT)

    assert backend.calls == []


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "empty"),
        ("   \n\t ", "empty"),
        ("x" * (MAX_TRANSCRIPT_CHARACTERS + 1), "limit"),
        ("Prospect: hi\x00\x01", "binary"),
    ],
    ids=["empty", "blank", "too-long", "binary"],
)
def test_an_unusable_transcript_is_refused_without_calling_the_model(
    text: str, message: str
) -> None:
    backend = ScriptedBackend([ANSWER])

    with pytest.raises(InvalidTranscriptError, match=message):
        extract(gateway(backend), TABLE, text)

    assert backend.calls == []


def test_a_model_failure_reaches_the_caller_unchanged() -> None:
    failure = ModelCallError(FailureKind.AUTHENTICATION, "bad key")

    with pytest.raises(ModelCallError) as caught:
        extract(gateway(ScriptedBackend([failure])), TABLE, TRANSCRIPT)

    assert caught.value.kind is FailureKind.AUTHENTICATION
