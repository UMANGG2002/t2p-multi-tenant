"""Settings, read from environment variables (or a local ``.env`` file).

The defaults match ``docker-compose.yml`` on localhost, so tests and a local ``uvicorn`` run
work with no setup. They are development-only credentials; production sets real values.
"""

from functools import lru_cache

from pydantic import SecretStr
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


@lru_cache
def get_settings() -> Settings:
    return Settings()
