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

A firm may store its own ``ModelConfig`` instead (see ``t2p.services.firm_llm``); it is built
the same way, except that its key must be its own: it never falls back to an environment key.

A missing or broken configuration does not stop the API starting: fee tables still work, and
every model call fails with ``not_configured`` and a message saying what to set.
"""

from typing import Any

from pydantic import BaseModel
from pydantic_ai.models import Model, infer_model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.providers import Provider, infer_provider_class
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings

from t2p.config import Settings
from t2p.llm.config import ModelConfig
from t2p.llm.errors import FailureKind, ModelCallError
from t2p.llm.gateway import (
    AttemptMode,
    AttemptResult,
    ModelBackend,
    ModelGateway,
    StructuredCall,
    ThreadLocalBackend,
)
from t2p.llm.pydantic_ai_backend import PydanticAIBackend, classify
from t2p.llm.retry import RetryPolicy

OPENAI_COMPATIBLE = "openai-compatible"
OFFLINE_TEST_MODEL = "test"


def build_gateway(settings: Settings, config: ModelConfig | None = None) -> ModelGateway:
    """A gateway for ``config`` (the server's own settings when omitted).

    Retries, deadline and concurrency always come from ``settings``. Each gateway has its own
    concurrency limit and rate-limit pause, so one firm's slow or rate-limited provider does
    not hold up firms using another.
    """
    config = config or ModelConfig.from_settings(settings)
    return ModelGateway(
        build_backend(settings, config),
        RetryPolicy(
            max_attempts=settings.llm_max_attempts,
            deadline_seconds=settings.llm_deadline_seconds,
        ),
        output_mode=config.output_mode,
        concurrency=settings.llm_concurrency,
    )


def build_backend(settings: Settings, config: ModelConfig | None = None) -> ModelBackend:
    config = config or ModelConfig.from_settings(settings)
    reason = configuration_problem(config)
    if reason is not None:
        return UnconfiguredBackend(reason)

    settings_for_model = model_settings(settings, config)
    # A fresh Model per thread, not one shared instance: see ThreadLocalBackend.
    return ThreadLocalBackend(lambda: PydanticAIBackend(_build_model(config), settings_for_model))


def configuration_problem(config: ModelConfig) -> str | None:
    """Why ``config`` cannot build a model, or None. Makes no network call."""
    try:
        _build_model(config)
    except ModelCallError as error:
        return error.detail
    except Exception as error:
        classified = classify(error)
        if classified is None:
            raise
        return classified.detail
    return None


def model_settings(settings: Settings, config: ModelConfig | None = None) -> ModelSettings:
    """Per-request settings. Provider SDK retries are always off: the gateway owns retrying."""
    config = config or ModelConfig.from_settings(settings)
    result = ModelSettings(max_retries=0, timeout=settings.llm_timeout_seconds)
    # Only sent when configured: some reasoning models reject a temperature setting.
    if config.temperature is not None:
        result["temperature"] = config.temperature
    if config.max_output_tokens is not None:
        result["max_tokens"] = config.max_output_tokens
    return result


def _build_model(config: ModelConfig) -> Model:
    if config.unusable_reason:
        raise ModelCallError(FailureKind.NOT_CONFIGURED, config.unusable_reason)
    configured = (config.model or "").strip()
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
        if not config.base_url:
            raise ModelCallError(
                FailureKind.NOT_CONFIGURED,
                f"LLM_MODEL uses {OPENAI_COMPATIBLE}, so LLM_BASE_URL must be set",
            )
        return OpenAIChatModel(
            model_name,
            # Local servers such as Ollama accept any key; the SDK insists on one being present.
            provider=OpenAIProvider(base_url=config.base_url, api_key=config.api_key or "unused"),
        )
    if config.keys_from_environment:
        return infer_model(configured)

    # A firm's model: the key it gave us, and never the provider variable in our environment
    # (the provider SDKs fall back to it when api_key is None, hence the explicit check).
    api_key = config.api_key
    if not api_key:
        raise ModelCallError(
            FailureKind.NOT_CONFIGURED, f"the {provider} model needs an api_key"
        )

    def provider_with_key(name: str) -> Provider[Any]:
        try:
            provider_class = infer_provider_class(name)
        except ValueError as error:
            raise ModelCallError(FailureKind.NOT_CONFIGURED, str(error)) from error
        return provider_class(api_key=api_key)

    return infer_model(configured, provider_factory=provider_with_key)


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
