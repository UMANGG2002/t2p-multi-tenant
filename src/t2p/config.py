"""Settings, read from environment variables (or a local ``.env`` file).

The defaults match ``docker-compose.yml`` on localhost, so tests and a local ``uvicorn`` run
work with no setup. They are development-only credentials; production sets real values.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # The API connects as t2p_app: not a superuser, cannot bypass row-level security,
    # owns no tables. Its password is applied by the migrate command from this URL.
    database_url: str = "postgresql+psycopg://t2p_app:t2p_app_dev_only@127.0.0.1:5432/t2p"

    # Migrations run as the schema owner. Only the migrate command uses this URL.
    migration_database_url: str = (
        "postgresql+psycopg://t2p_owner:t2p_owner_dev_only@127.0.0.1:5432/t2p"
    )

    # Base64 of 32 random bytes; encrypts webhook secrets at rest. The default decodes to
    # "t2p-development-only-not-secret!" so it is obviously not for production. Generate one with:
    #   python -c "import base64, secrets; \
    #              print(base64.b64encode(secrets.token_bytes(32)).decode())"
    secret_encryption_key: SecretStr = SecretStr("dDJwLWRldmVsb3BtZW50LW9ubHktbm90LXNlY3JldCE=")

    # ---- language model: provider and model are configuration, never code (see t2p.llm.factory)
    # provider:model (key from the provider's own variable, e.g. ANTHROPIC_API_KEY),
    # openai-compatible:<model> with LLM_BASE_URL and LLM_API_KEY, or "test" (offline, fake output).
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_api_key: SecretStr | None = None
    # auto: structured output via tool calling, falling back to schema-in-prompt if unsupported.
    llm_output_mode: Literal["auto", "tool", "native", "prompted"] = "auto"
    llm_temperature: float | None = Field(default=None, ge=0, le=2)  # unset = provider default
    llm_max_output_tokens: int | None = Field(default=None, gt=0)
    llm_timeout_seconds: float = Field(default=60, gt=0)  # one attempt
    llm_deadline_seconds: float = Field(default=180, gt=0)  # one call, all retries included
    llm_max_attempts: int = Field(default=4, ge=1)
    llm_concurrency: int = Field(default=4, ge=1)  # simultaneous model calls per process

    # A firm may store its own model, API key and (for openai-compatible) endpoint through
    # PUT /firm/llm; its calls then use those instead of the settings above. Off = every firm
    # uses the server's model and stored firm settings are ignored.
    llm_firm_settings_enabled: bool = True
    # Comma-separated hosts a firm's openai-compatible base_url may name even though they are
    # private or plain http (e.g. an in-cluster vLLM). Every other host must be public https.
    llm_firm_allowed_base_url_hosts: str = ""

    @property
    def firm_allowed_base_url_hosts(self) -> frozenset[str]:
        return frozenset(
            host.strip().lower()
            for host in self.llm_firm_allowed_base_url_hosts.split(",")
            if host.strip()
        )

    # Batch imports. Workers run inside the API process by default; set import_workers to 0
    # and run `python -m t2p.tools.worker` separately to keep imports off the API's CPU.
    import_workers: int = Field(default=2, ge=0)
    import_lease_seconds: float = Field(default=300, gt=0)  # before another worker may take over


@lru_cache
def get_settings() -> Settings:
    return Settings()
