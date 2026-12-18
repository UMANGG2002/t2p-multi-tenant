"""Which model to call and how: the server's settings, or one firm's own.

Only what a firm may choose lives here (model, key, endpoint, output mode, temperature, token
limit). Timeouts, retries and concurrency always come from the server's ``Settings``: they
protect the process, so a firm cannot change them.
"""

from dataclasses import dataclass, field

from t2p.config import Settings
from t2p.llm.gateway import OutputMode


@dataclass(frozen=True)
class ModelConfig:
    model: str | None
    base_url: str | None = None
    # Compared (so a changed key builds a new gateway) but never printed.
    api_key: str | None = field(default=None, repr=False)
    output_mode: OutputMode = "auto"
    temperature: float | None = None
    max_output_tokens: int | None = None
    # True only for the server's own settings. A firm's model must bring its own key: it must
    # never fall back to the provider key in the server's environment.
    keys_from_environment: bool = True
    # Set when a firm's stored settings exist but cannot be used (e.g. the key no longer
    # decrypts). Every call then fails with this reason instead of using someone else's model.
    unusable_reason: str | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> "ModelConfig":
        return cls(
            model=settings.llm_model,
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key.get_secret_value() if settings.llm_api_key else None,
            output_mode=settings.llm_output_mode,
            temperature=settings.llm_temperature,
            max_output_tokens=settings.llm_max_output_tokens,
        )
