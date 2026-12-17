"""One model attempt through Pydantic AI, with its failures mapped to ``FailureKind``.

Pydantic AI already sorts provider errors into categories (rate limit, timeout, authentication
and so on) for every provider it supports. ``classify`` maps those categories to ours; plain HTTP
errors are mapped by status code as a fallback.
"""

from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai import exceptions as pai
from pydantic_ai.models import Model
from pydantic_ai.output import NativeOutput, PromptedOutput, ToolOutput
from pydantic_ai.settings import ModelSettings

from t2p.llm.errors import FailureKind, ModelCallError
from t2p.llm.gateway import AttemptMode, AttemptResult, StructuredCall

# Order matters: more specific exception types come before the ones they inherit from.
_KINDS: tuple[tuple[type[BaseException], FailureKind], ...] = (
    (pai.ModelRateLimitError, FailureKind.RATE_LIMITED),
    (pai.ModelQuotaExceededError, FailureKind.QUOTA_EXHAUSTED),
    (pai.ModelTimeoutError, FailureKind.TIMEOUT),
    (pai.ModelRequestTimeout, FailureKind.TIMEOUT),
    (pai.RunTimedOut, FailureKind.TIMEOUT),
    (pai.ModelAuthenticationError, FailureKind.AUTHENTICATION),
    (pai.ModelNotFoundError, FailureKind.MODEL_NOT_FOUND),
    (pai.ModelFeatureUnsupportedError, FailureKind.UNSUPPORTED),
    (pai.ModelSchemaTooComplexError, FailureKind.UNSUPPORTED),
    (pai.ModelRequestRejectedError, FailureKind.REQUEST_REJECTED),
    (pai.ContentFilterError, FailureKind.CONTENT_FILTERED),
    (pai.ModelEmptyResponseError, FailureKind.INVALID_OUTPUT),
    (pai.ModelInvalidResponseError, FailureKind.INVALID_OUTPUT),
    (pai.ModelConnectionError, FailureKind.UNAVAILABLE),
    (pai.ModelServerError, FailureKind.UNAVAILABLE),
    (pai.ModelUnavailableError, FailureKind.UNAVAILABLE),
    (pai.UnexpectedModelBehavior, FailureKind.INVALID_OUTPUT),
    (pai.UserError, FailureKind.NOT_CONFIGURED),
)

_OUTPUT_WRAPPERS = {"tool": ToolOutput, "native": NativeOutput, "prompted": PromptedOutput}


def classify(error: BaseException) -> ModelCallError | None:
    """Our view of a Pydantic AI failure, or None if it is not a model failure (a bug)."""
    retry_after = getattr(error, "retry_after", None)
    if isinstance(error, pai.ModelHTTPError):
        kind = _kind_for_status(error.status_code)
    else:
        kind = next((kind for type_, kind in _KINDS if isinstance(error, type_)), None)
        if kind is None and isinstance(error, pai.ModelAPIError):
            kind = FailureKind.UNAVAILABLE  # an API failure Pydantic AI did not categorise
    if kind is None:
        return None
    return ModelCallError(kind, str(error) or type(error).__name__, retry_after=retry_after)


def _kind_for_status(status: int) -> FailureKind:
    match status:
        case 429:
            return FailureKind.RATE_LIMITED
        case 401 | 403:
            return FailureKind.AUTHENTICATION
        case 404:
            return FailureKind.MODEL_NOT_FOUND
        case 408:
            return FailureKind.TIMEOUT
        case _ if status >= 500:
            return FailureKind.UNAVAILABLE
        case _:
            return FailureKind.REQUEST_REJECTED


class PydanticAIBackend:
    """Runs one structured call on a Pydantic AI model.

    ``output_repairs`` is how many times the model is shown its own validation error and asked
    to correct it within one attempt.
    """

    def __init__(self, model: Model, settings: ModelSettings, *, output_repairs: int = 1) -> None:
        self._model = model
        self._settings = settings
        self._output_repairs = output_repairs

    @property
    def model_name(self) -> str:
        return f"{self._model.system}:{self._model.model_name}"

    def attempt[T: BaseModel](
        self, call: StructuredCall[T], *, mode: AttemptMode
    ) -> AttemptResult[T]:
        agent = Agent(
            self._model,
            output_type=_OUTPUT_WRAPPERS[mode](call.output_type),
            instructions=call.instructions,
            retries=self._output_repairs,
            model_settings=self._settings,
        )
        try:
            result = agent.run_sync(call.user_content)
        except Exception as error:
            classified = classify(error)
            if classified is None:
                raise
            raise classified from error

        return AttemptResult(
            output=result.output,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            raw_messages=result.all_messages_json(),
        )
