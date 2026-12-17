"""Bring a database up to date: ``python -m t2p.db.migrate``.

1. Runs every pending migration as the schema owner (``MIGRATION_DATABASE_URL``).
2. Gives the runtime role ``t2p_app`` its login password, taken from ``DATABASE_URL``.
   The password lives only in the environment, never in a migration file.

Safe to run repeatedly: applied migrations are skipped and the password is simply re-set.
"""

from pathlib import Path

from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import create_engine, make_url
from sqlalchemy.pool import NullPool

from t2p.config import get_settings

RUNTIME_ROLE = "t2p_app"
MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def alembic_config(owner_url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    # ConfigParser treats "%" as interpolation, so escape it in passwords.
    config.set_main_option("sqlalchemy.url", owner_url.replace("%", "%%"))
    return config


def upgrade(owner_url: str, runtime_url: str) -> None:
    """Apply all migrations, then let the runtime role log in with its configured password."""
    command.upgrade(alembic_config(owner_url), "head")
    _enable_runtime_login(owner_url, runtime_url)


def downgrade_to_base(owner_url: str) -> None:
    """Undo every migration. Used by tests to prove migrations reverse cleanly."""
    command.downgrade(alembic_config(owner_url), "base")


def _enable_runtime_login(owner_url: str, runtime_url: str) -> None:
    runtime = make_url(runtime_url)
    if runtime.username != RUNTIME_ROLE:
        raise ValueError(f"DATABASE_URL must connect as {RUNTIME_ROLE!r}, not {runtime.username!r}")
    if not runtime.password:
        raise ValueError("DATABASE_URL must include a password for the runtime role")

    engine = create_engine(owner_url, poolclass=NullPool)
    with engine.begin() as connection:
        # ALTER ROLE cannot take bind parameters, so compose it with safe quoting instead.
        statement = sql.SQL("ALTER ROLE {role} WITH LOGIN PASSWORD {password}").format(
            role=sql.Identifier(RUNTIME_ROLE), password=sql.Literal(str(runtime.password))
        )
        connection.exec_driver_sql(statement.as_string())
    engine.dispose()


def main() -> None:
    settings = get_settings()
    upgrade(settings.migration_database_url, settings.database_url)
    print("database is up to date")


if __name__ == "__main__":
    main()
