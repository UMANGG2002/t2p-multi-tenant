"""Building the gateway from configuration alone."""

import pytest
from pydantic import BaseModel, SecretStr, ValidationError

from t2p.config import Settings
from t2p.llm import FailureKind, ModelCallError, StructuredCall
from t2p.llm.factory import build_backend, build_gateway, model_settings
from t2p.llm.pydantic_ai_backend import PydanticAIBackend


class Answer(BaseModel):
    value: str


CALL = StructuredCall(instructions="Answer.", user_content="Question?", output_type=Answer)


def settings(**overrides: object) -> Settings:
    return Settings(**overrides)  # type: ignore[arg-type]


def not_configured_reason(configured: Settings) -> str:
    with pytest.raises(ModelCallError) as caught:
        build_gateway(configured).call(CALL)
    assert caught.value.kind is FailureKind.NOT_CONFIGURED
    assert caught.value.attempts == 1
    return caught.value.detail


def test_without_a_model_every_call_says_what_to_set() -> None:
    assert "LLM_MODEL is not set" in not_configured_reason(settings(llm_model=None))


@pytest.mark.parametrize("value", ["just-a-name", "openai:", ":model"])
def test_a_malformed_model_string_is_explained(value: str) -> None:
    assert "provider:model" in not_configured_reason(settings(llm_model=value))


def test_a_missing_provider_key_is_explained(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    assert "OPENAI_API_KEY" in not_configured_reason(settings(llm_model="openai:any-model"))


def test_an_unknown_provider_is_explained() -> None:
    assert not_configured_reason(settings(llm_model="no-such-provider:model"))


def test_openai_compatible_needs_a_base_url() -> None:
    reason = not_configured_reason(settings(llm_model="openai-compatible:local-model"))

    assert "LLM_BASE_URL" in reason


def test_openai_compatible_builds_with_base_url_and_key() -> None:
    backend = build_backend(
        settings(
            llm_model="openai-compatible:local-model",
            llm_base_url="http://127.0.0.1:11434/v1",
            llm_api_key=SecretStr("sk-local"),
        )
    )

    assert isinstance(backend, PydanticAIBackend)
    assert backend.model_name.endswith(":local-model")


def test_a_named_provider_builds_from_its_own_key_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")

    backend = build_backend(settings(llm_model="anthropic:any-model"))

    assert isinstance(backend, PydanticAIBackend)
    assert backend.model_name == "anthropic:any-model"


def test_the_offline_test_model_answers_without_a_network() -> None:
    result = build_gateway(settings(llm_model="test")).call(CALL)

    assert isinstance(result.output, Answer)
    assert result.metadata.attempts == 1


def test_provider_sdk_retries_are_always_off() -> None:
    assert model_settings(settings())["max_retries"] == 0


def test_temperature_and_token_limit_are_sent_only_when_configured() -> None:
    default = model_settings(settings())
    configured = model_settings(settings(llm_temperature=0, llm_max_output_tokens=2_000))

    assert "temperature" not in default
    assert "max_tokens" not in default
    assert configured["temperature"] == 0
    assert configured["max_tokens"] == 2_000


def test_timeout_comes_from_settings() -> None:
    assert model_settings(settings(llm_timeout_seconds=12))["timeout"] == 12


@pytest.mark.parametrize(
    "overrides",
    [
        {"llm_output_mode": "json"},
        {"llm_concurrency": 0},
        {"llm_max_attempts": 0},
        {"llm_temperature": 5},
        {"llm_timeout_seconds": 0},
    ],
)
def test_impossible_settings_are_refused_at_startup(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        settings(**overrides)


def test_an_unconfigured_gateway_says_so_in_its_name() -> None:
    assert build_gateway(settings(llm_model=None)).model_name == "unconfigured"


def test_a_bug_while_building_the_model_is_not_disguised(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_: str) -> None:
        raise KeyError("bug in our code")

    monkeypatch.setattr("t2p.llm.factory.infer_model", broken)

    with pytest.raises(KeyError):
        build_backend(settings(llm_model="anthropic:any-model"))
