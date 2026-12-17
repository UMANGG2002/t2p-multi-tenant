"""Properties of the migrated schema that keep firms apart.

These read the database catalogue, so they also cover tables added by later migrations.
"""

import pytest
from sqlalchemy import Engine, inspect, text

from t2p.db.tables import metadata
from tests.integration.conftest import application_tables

pytestmark = pytest.mark.integration


def test_runtime_role_cannot_bypass_row_level_security(owner_engine: Engine) -> None:
    with owner_engine.connect() as connection:
        role = connection.execute(
            text(
                "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolcanlogin "
                "FROM pg_roles WHERE rolname = 't2p_app'"
            )
        ).one()

    assert role._asdict() == {
        "rolsuper": False,
        "rolbypassrls": False,
        "rolcreaterole": False,
        "rolcreatedb": False,
        "rolcanlogin": True,
    }


def test_runtime_role_owns_nothing(owner_engine: Engine) -> None:
    """Row-level security does not apply to a table's owner unless forced; owning nothing
    removes that path entirely."""
    with owner_engine.connect() as connection:
        owned = connection.execute(
            text(
                "SELECT relname FROM pg_class "
                "WHERE relowner = (SELECT oid FROM pg_roles WHERE rolname = 't2p_app')"
            )
        ).all()

    assert owned == []


def test_every_table_has_forced_row_level_security_and_a_policy(owner_engine: Engine) -> None:
    tables = application_tables(owner_engine)
    with owner_engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
                "       (SELECT count(*) FROM pg_policies p WHERE p.tablename = c.relname) "
                "         AS policies "
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relname = ANY(:tables)"
            ),
            {"tables": tables},
        ).all()

    unprotected = [
        row.relname
        for row in rows
        if not (row.relrowsecurity and row.relforcerowsecurity and row.policies > 0)
    ]
    assert len(rows) == len(tables)
    assert unprotected == []


def test_every_table_is_owned_by_a_firm(owner_engine: Engine) -> None:
    """Every table except firms itself must carry firm_id, so a policy can scope it."""
    inspector = inspect(owner_engine)
    without_firm_id = [
        table
        for table in application_tables(owner_engine)
        if table != "firms"
        and "firm_id" not in {column["name"] for column in inspector.get_columns(table)}
    ]

    assert without_firm_id == []


def test_table_definitions_match_the_migrated_database(owner_engine: Engine) -> None:
    """t2p/db/tables.py is written by hand; this catches it drifting from the migrations."""
    inspector = inspect(owner_engine)
    defined = {
        name: {column.name for column in table.columns} for name, table in metadata.tables.items()
    }
    migrated = {
        name: {column["name"] for column in inspector.get_columns(name)}
        for name in application_tables(owner_engine)
    }

    assert defined == migrated
