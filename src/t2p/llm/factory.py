"""Building the gateway from configuration. The only place a provider is chosen.

``LLM_MODEL`` takes one of three forms:

- ``provider:model`` for any provider Pydantic AI supports, e.g. ``anthropic:<model>``,
  ``openai:<model>``, ``google-gla:<model>``, ``groq:<model>``, ``openrouter:<model>``. The key
  comes from that provider's usual environment variable (``ANTHROPIC_API_KEY``,
  ``OPENAI_API_KEY``, ``GEMINI_API_KEY``...).
- ``openai-compatible:<model>`` for any endpoint speaking the OpenAI API (vLLM, Ollama, Azure,
  a gateway...), with ``LLM_BASE_URL`` and ``LLM_API_KEY``.
- ``test`` for Pydantic AI's offline test model, which returns schema-valid but meaningless
  output. For smoke tests only.

A missing or broken configuration does not stop the API starting: fee tables still work, and
every model call fails with ``not_configured`` and a message saying what to set.
"""

from pydantic import BaseModel
from pydantic_ai.models import Model, infer_model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings

from t2p.config import Settings
from t2p.llm.errors import FailureKind, ModelCallError
from t2p.llm.gateway import AttemptMode, AttemptResult, ModelBackend, ModelGateway, StructuredCall
from t2p.llm.pydantic_ai_backend import PydanticAIBackend, classify
from t2p.llm.retry import RetryPolicy

OPENAI_COMPATIBLE = "openai-compatible"
OFFLINE_TEST_MODEL = "test"


def build_gateway(settings: Settings) -> ModelGateway:
    return ModelGateway(
        build_backend(settings),
        RetryPolicy(
            max_attempts=settings.llm_max_attempts,
            deadline_seconds=settings.llm_deadline_seconds,
        ),
        output_mode=settings.llm_output_mode,
        concurrency=settings.llm_concurrency,
    )


def build_backend(settings: Settings) -> ModelBackend:
    try:
        model = _build_model(settings)
    except ModelCallError as error:
        return UnconfiguredBackend(error.detail)
    except Exception as error:
        classified = classify(error)
        if classified is None:
            raise
        return UnconfiguredBackend(classified.detail)
    return PydanticAIBackend(model, model_settings(settings))


def model_settings(settings: Settings) -> ModelSettings:
    """Per-request settings. Provider SDK retries are always off: the gateway owns retrying."""
    result = ModelSettings(max_retries=0, timeout=settings.llm_timeout_seconds)
    # Only sent when configured: some reasoning models reject a temperature setting.
    if settings.llm_temperature is not None:
        result["temperature"] = settings.llm_temperature
    if settings.llm_max_output_tokens is not None:
        result["max_tokens"] = settings.llm_max_output_tokens
    return result


def _build_model(settings: Settings) -> Model:
    configured = (settings.llm_model or "").strip()
    if not configured:
        raise ModelCallError(
            FailureKind.NOT_CONFIGURED,
            "LLM_MODEL is not set. Set it to provider:model (for example anthropic:<model>) "
            "and that provider's API key variable.",
        )
    if configured == OFFLINE_TEST_MODEL:
        return TestModel()

    provider, separator, model_name = configured.partition(":")
    if not provider or not separator or not model_name:
        raise ModelCallError(
            FailureKind.NOT_CONFIGURED,
            f"LLM_MODEL={configured!r} must look like provider:model",
        )
    if provider == OPENAI_COMPATIBLE:
        if not settings.llm_base_url:
            raise ModelCallError(
                FailureKind.NOT_CONFIGURED,
                f"LLM_MODEL uses {OPENAI_COMPATIBLE}, so LLM_BASE_URL must be set",
            )
        api_key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else None
        return OpenAIChatModel(
            model_name,
            # Local servers such as Ollama accept any key; the SDK insists on one being present.
            provider=OpenAIProvider(base_url=settings.llm_base_url, api_key=api_key or "unused"),
        )
    return infer_model(configured)


class UnconfiguredBackend:
    """Stands in when the model cannot be built, so every call says why instead of crashing."""

    def __init__(self, reason: str) -> None:
        self._reason = reason

    @property
    def model_name(self) -> str:
        return "unconfigured"

    def attempt[T: BaseModel](
        self, call: StructuredCall[T], *, mode: AttemptMode
    ) -> AttemptResult[T]:
        raise ModelCallError(FailureKind.NOT_CONFIGURED, self._reason)
