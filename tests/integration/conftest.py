"""Fixtures for tests that need a real PostgreSQL.

Each test session creates a fresh database, migrates it, and drops it at the end, so tests
never touch the development database. Connection details come from TEST_DATABASE_URL, which
defaults to the Postgres in docker-compose.yml (start it with ``docker compose up -d postgres``).

If Postgres is unreachable these tests are skipped with a clear message, unless
T2P_REQUIRE_DB=1 (set in CI), in which case they fail.
"""

import os
import secrets
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from t2p.config import get_settings
from t2p.db import make_engine
from t2p.db.migrate import upgrade

DEFAULT_ADMIN_URL = "postgresql+psycopg://t2p_owner:t2p_owner_dev_only@127.0.0.1:5432/postgres"
# Roles are shared by every database on the server, so tests reuse the configured runtime
# password: running them must not lock a running API out of the development database.
RUNTIME_PASSWORD = make_url(get_settings().database_url).password


@dataclass(frozen=True)
class DatabaseUrls:
    owner_url: str
    runtime_url: str


@pytest.fixture(scope="session")
def test_database() -> Iterator[DatabaseUrls]:
    admin_url = make_url(os.environ.get("TEST_DATABASE_URL", DEFAULT_ADMIN_URL))
    admin = create_engine(admin_url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect():
            pass
    except OperationalError as error:
        message = (
            f"PostgreSQL is not reachable at {admin_url.render_as_string(hide_password=True)}. "
            "Start it with: docker compose up -d postgres"
        )
        if os.environ.get("T2P_REQUIRE_DB") == "1":
            pytest.fail(f"{message}\n{error}")
        pytest.skip(message)

    name = f"t2p_test_{secrets.token_hex(4)}"
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))

    database = DatabaseUrls(
        owner_url=admin_url.set(database=name).render_as_string(hide_password=False),
        runtime_url=admin_url.set(
            database=name, username="t2p_app", password=RUNTIME_PASSWORD
        ).render_as_string(hide_password=False),
    )
    upgrade(database.owner_url, database.runtime_url)
    try:
        yield database
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(scope="session")
def owner_engine(test_database: DatabaseUrls) -> Iterator[Engine]:
    """Connects as the schema owner, which as a superuser bypasses row-level security.

    Tests use it only to arrange data and to inspect the schema, never to check isolation.
    """
    engine = make_engine(test_database.owner_url, pool_size=2)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app_engine(test_database: DatabaseUrls) -> Iterator[Engine]:
    """Connects as t2p_app, exactly as the API does."""
    engine = make_engine(test_database.runtime_url, pool_size=2)
    yield engine
    engine.dispose()


def application_tables(engine: Engine) -> list[str]:
    """Every table the migrations created, read from the database itself.

    Tests loop over this list rather than naming tables, so a table added by a later migration
    is covered automatically.
    """
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT tablename FROM pg_tables "
                "WHERE schemaname = 'public' AND tablename <> 'alembic_version' "
                "ORDER BY tablename"
            )
        )
        return [row.tablename for row in rows]


@pytest.fixture(autouse=True)
def _empty_tables(owner_engine: Engine) -> Iterator[None]:
    yield
    tables = ", ".join(f'"{name}"' for name in application_tables(owner_engine))
    with owner_engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} CASCADE"))
