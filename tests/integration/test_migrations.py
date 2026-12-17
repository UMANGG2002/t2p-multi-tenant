"""The migrate command: repeatable, reversible, and strict about the runtime role."""

import secrets
from collections.abc import Callable, Iterator

import pytest
from sqlalchemy import URL, Engine, create_engine, make_url, text
from sqlalchemy.pool import NullPool

from t2p.db.migrate import downgrade_to_base, upgrade
from tests.integration.conftest import DatabaseUrls

pytestmark = pytest.mark.integration


@pytest.fixture
def scratch_database(test_database: DatabaseUrls) -> Iterator[DatabaseUrls]:
    """A second, empty database, so these tests can migrate up and down freely."""
    owner = make_url(test_database.owner_url)
    admin = create_engine(owner, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    name = f"t2p_scratch_{secrets.token_hex(4)}"
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield DatabaseUrls(
            owner_url=owner.set(database=name).render_as_string(hide_password=False),
            runtime_url=make_url(test_database.runtime_url)
            .set(database=name)
            .render_as_string(hide_password=False),
        )
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


def _tables(url: str) -> set[str]:
    engine: Engine = create_engine(url, poolclass=NullPool)
    with engine.connect() as connection:
        names = connection.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        ).scalars()
        result = set(names)
    engine.dispose()
    return result


def test_upgrade_is_safe_to_run_twice(scratch_database: DatabaseUrls) -> None:
    upgrade(scratch_database.owner_url, scratch_database.runtime_url)
    upgrade(scratch_database.owner_url, scratch_database.runtime_url)

    assert "firms" in _tables(scratch_database.owner_url)


def test_migrations_reverse_cleanly_and_reapply(scratch_database: DatabaseUrls) -> None:
    upgrade(scratch_database.owner_url, scratch_database.runtime_url)
    downgrade_to_base(scratch_database.owner_url)

    assert _tables(scratch_database.owner_url) == {"alembic_version"}

    upgrade(scratch_database.owner_url, scratch_database.runtime_url)
    assert {"firms", "api_keys", "fee_table_versions", "fee_table_rows"} <= _tables(
        scratch_database.owner_url
    )


def test_runtime_role_can_log_in_after_upgrade(scratch_database: DatabaseUrls) -> None:
    upgrade(scratch_database.owner_url, scratch_database.runtime_url)

    engine = create_engine(scratch_database.runtime_url, poolclass=NullPool)
    with engine.connect() as connection:
        user = connection.execute(text("SELECT current_user")).scalar_one()
    engine.dispose()

    assert user == "t2p_app"


def _without_password(url: URL) -> URL:
    # URL.set(password=None) means "leave unchanged", so replace the field directly.
    return url._replace(password=None)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        pytest.param(
            lambda url: url.set(username="t2p_owner"), "must connect as 't2p_app'", id="wrong-role"
        ),
        pytest.param(_without_password, "must include a password", id="no-password"),
    ],
)
def test_upgrade_refuses_a_misconfigured_runtime_url(
    scratch_database: DatabaseUrls, change: Callable[[URL], URL], message: str
) -> None:
    runtime_url = change(make_url(scratch_database.runtime_url))

    with pytest.raises(ValueError, match=message):
        upgrade(scratch_database.owner_url, runtime_url.render_as_string(hide_password=False))


def test_upgrade_strips_dangerous_attributes_from_an_existing_role(
    scratch_database: DatabaseUrls, owner_engine: Engine
) -> None:
    """Roles are cluster-wide; one created elsewhere must not keep BYPASSRLS or SUPERUSER."""
    with owner_engine.begin() as connection:
        connection.execute(text("ALTER ROLE t2p_app BYPASSRLS CREATEDB"))

    upgrade(scratch_database.owner_url, scratch_database.runtime_url)

    with owner_engine.connect() as connection:
        role = connection.execute(
            text("SELECT rolbypassrls, rolcreatedb FROM pg_roles WHERE rolname = 't2p_app'")
        ).one()
    assert (role.rolbypassrls, role.rolcreatedb) == (False, False)
