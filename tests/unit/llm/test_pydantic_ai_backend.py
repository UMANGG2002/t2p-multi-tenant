"""The Pydantic AI adapter: error mapping, output modes, and real runs on stand-in models."""

import json

import pytest
from pydantic import BaseModel
from pydantic_ai import exceptions as pai
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.settings import ModelSettings

from t2p.llm import FailureKind, ModelCallError, StructuredCall
from t2p.llm.pydantic_ai_backend import PydanticAIBackend, classify


class Answer(BaseModel):
    value: str
    count: int


CALL = StructuredCall(instructions="Answer.", user_content="Question?", output_type=Answer)
SETTINGS = ModelSettings(max_retries=0)

# ------------------------------------------------------------------ error mapping


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (pai.ModelRateLimitError("m", "slow down", retry_after=3), FailureKind.RATE_LIMITED),
        (pai.ModelQuotaExceededError("m", "no credit"), FailureKind.QUOTA_EXHAUSTED),
        (pai.ModelTimeoutError("m", "timed out"), FailureKind.TIMEOUT),
        (pai.ModelRequestTimeout("m", 30.0), FailureKind.TIMEOUT),
        (pai.RunTimedOut("run deadline"), FailureKind.TIMEOUT),
        (pai.ModelConnectionError("m", "refused"), FailureKind.UNAVAILABLE),
        (pai.ModelServerError("m", "500"), FailureKind.UNAVAILABLE),
        (pai.ModelOverloadedError("m", "busy"), FailureKind.UNAVAILABLE),
        (pai.ModelAuthenticationError("m", "bad key"), FailureKind.AUTHENTICATION),
        (pai.ModelNotFoundError("m", "no such model"), FailureKind.MODEL_NOT_FOUND),
        (pai.ModelFeatureUnsupportedError("m", "tools", "no tools"), FailureKind.UNSUPPORTED),
        (pai.ModelSchemaTooComplexError("m", "schema"), FailureKind.UNSUPPORTED),
        (pai.ModelContextWindowExceededError("m", "too long"), FailureKind.REQUEST_REJECTED),
        (pai.ModelRequestRejectedError("m", "bad request"), FailureKind.REQUEST_REJECTED),
        (pai.ContentFilterError("refused"), FailureKind.CONTENT_FILTERED),
        (pai.ModelEmptyResponseError("m", "empty"), FailureKind.INVALID_OUTPUT),
        (pai.ModelInvalidResponseError("m", "garbled"), FailureKind.INVALID_OUTPUT),
        (pai.UnexpectedModelBehavior("bad output"), FailureKind.INVALID_OUTPUT),
        (pai.UserError("set OPENAI_API_KEY"), FailureKind.NOT_CONFIGURED),
        (pai.ModelAPIError("m", "something new"), FailureKind.UNAVAILABLE),
    ],
    ids=lambda value: type(value).__name__ if isinstance(value, Exception) else str(value),
)
def test_pydantic_ai_failures_map_to_our_kinds(error: Exception, kind: FailureKind) -> None:
    classified = classify(error)

    assert classified is not None
    assert classified.kind is kind


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (429, FailureKind.RATE_LIMITED),
        (401, FailureKind.AUTHENTICATION),
        (403, FailureKind.AUTHENTICATION),
        (404, FailureKind.MODEL_NOT_FOUND),
        (408, FailureKind.TIMEOUT),
        (500, FailureKind.UNAVAILABLE),
        (503, FailureKind.UNAVAILABLE),
        (400, FailureKind.REQUEST_REJECTED),
        (422, FailureKind.REQUEST_REJECTED),
    ],
)
def test_plain_http_errors_map_by_status(status: int, kind: FailureKind) -> None:
    classified = classify(pai.ModelHTTPError(status, "m"))

    assert classified is not None
    assert classified.kind is kind


def test_retry_after_is_carried_over() -> None:
    classified = classify(pai.ModelRateLimitError("m", "slow down", retry_after=7.5))

    assert classified is not None
    assert classified.retry_after == 7.5


def test_errors_that_are_not_model_failures_are_left_alone() -> None:
    """A bug in our code must surface as itself, not be retried as a model failure."""
    assert classify(KeyError("oops")) is None


# ------------------------------------------------------------------ real runs on stand-in models


def tool_answer(args: dict[str, object]) -> FunctionModel:
    def respond(_: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    return FunctionModel(respond, model_name="stand-in")


def test_tool_output_is_validated_and_returned() -> None:
    backend = PydanticAIBackend(tool_answer({"value": "yes", "count": 2}), SETTINGS)

    result = backend.attempt(CALL, mode="tool")

    assert result.output == Answer(value="yes", count=2)
    assert result.input_tokens is not None
    assert json.loads(result.raw_messages)


def test_prompted_output_reads_json_from_text() -> None:
    def respond(_: list[ModelMessage], __: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[TextPart('{"value": "text", "count": 3}')])

    backend = PydanticAIBackend(FunctionModel(respond, model_name="stand-in"), SETTINGS)

    assert backend.attempt(CALL, mode="prompted").output == Answer(value="text", count=3)


def test_output_that_never_matches_the_schema_becomes_invalid_output() -> None:
    backend = PydanticAIBackend(tool_answer({"value": "yes", "count": "many"}), SETTINGS)

    with pytest.raises(ModelCallError) as caught:
        backend.attempt(CALL, mode="tool")

    assert caught.value.kind is FailureKind.INVALID_OUTPUT


def test_one_bad_answer_is_repaired_within_the_attempt() -> None:
    """The model is shown its validation error once and corrects itself."""
    answers = iter([{"value": "yes", "count": "many"}, {"value": "yes", "count": 4}])

    def respond(_: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, next(answers))])

    backend = PydanticAIBackend(FunctionModel(respond, model_name="stand-in"), SETTINGS)

    assert backend.attempt(CALL, mode="tool").output == Answer(value="yes", count=4)


def test_a_provider_error_during_the_run_is_classified() -> None:
    def respond(_: list[ModelMessage], __: AgentInfo) -> ModelResponse:
        raise pai.ModelRateLimitError("stand-in", "slow down", retry_after=2)

    backend = PydanticAIBackend(FunctionModel(respond, model_name="stand-in"), SETTINGS)

    with pytest.raises(ModelCallError) as caught:
        backend.attempt(CALL, mode="tool")

    assert (caught.value.kind, caught.value.retry_after) == (FailureKind.RATE_LIMITED, 2)


def test_a_bug_in_the_run_is_not_disguised() -> None:
    def respond(_: list[ModelMessage], __: AgentInfo) -> ModelResponse:
        raise ZeroDivisionError("bug")

    backend = PydanticAIBackend(FunctionModel(respond, model_name="stand-in"), SETTINGS)

    with pytest.raises(ZeroDivisionError):
        backend.attempt(CALL, mode="tool")


def test_model_name_names_the_provider_and_model() -> None:
    backend = PydanticAIBackend(tool_answer({}), SETTINGS)

    assert backend.model_name == "function:stand-in"
