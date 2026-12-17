"""Transactions scoped to one firm.

Every query on firm-owned data runs inside ``tenant_tx(engine, firm_id)``. It opens a
transaction and sets ``app.firm_id`` for that transaction only (``set_config(..., true)``, the
same as ``SET LOCAL``). PostgreSQL row-level security policies compare each row's ``firm_id``
with that setting, so a query that forgot its ``WHERE firm_id = ...`` still sees only the
caller's rows. With no firm set, every firm-owned table returns zero rows.

Because the setting is transaction-local, a pooled connection never carries one firm's
setting into another request.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Connection, Engine, text


@dataclass(frozen=True)
class TenantTx:
    """An open transaction in which only ``firm_id``'s rows are visible.

    Repository functions take a ``TenantTx``, not a bare connection, so a query cannot run
    without a firm in scope.
    """

    connection: Connection
    firm_id: UUID


@contextmanager
def tenant_tx(engine: Engine, firm_id: UUID) -> Iterator[TenantTx]:
    """Run a transaction as ``firm_id``. Commits on success, rolls back on any exception."""
    if not isinstance(firm_id, UUID):  # pyright: ignore[reportUnnecessaryIsInstance]
        raise TypeError(f"firm_id must be a UUID, got {type(firm_id).__name__}")
    with engine.begin() as connection:
        _set_transaction_setting(connection, "app.firm_id", str(firm_id))
        yield TenantTx(connection=connection, firm_id=firm_id)


@contextmanager
def api_key_lookup_tx(engine: Engine, key_hash: bytes) -> Iterator[Connection]:
    """A transaction that can see only the API key row whose hash is ``key_hash``.

    Used once per request, before the firm is known, to find which firm a key belongs to.
    No firm is in scope, so no firm-owned data is visible.
    """
    with engine.begin() as connection:
        _set_transaction_setting(connection, "app.api_key_hash", key_hash.hex())
        yield connection


def _set_transaction_setting(connection: Connection, name: str, value: str) -> None:
    connection.execute(
        text("SELECT set_config(:name, :value, true)"), {"name": name, "value": value}
    )
