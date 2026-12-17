"""Firms and their API keys."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, insert, select

from t2p.db import TenantTx
from t2p.db.tables import api_keys, fee_table_versions, firms


@dataclass(frozen=True)
class FirmRecord:
    id: UUID
    name: str
    contact_email: str
    created_at: datetime
    fee_table_version: int | None


def insert_firm(
    tx: TenantTx, *, name: str, contact_email: str, webhook_secret_ciphertext: bytes
) -> None:
    """Create the firm whose id is in scope. Row-level security refuses any other id."""
    tx.connection.execute(
        insert(firms).values(
            id=tx.firm_id,
            name=name,
            contact_email=contact_email,
            webhook_secret_ciphertext=webhook_secret_ciphertext,
        )
    )


def insert_api_key(tx: TenantTx, *, key_hash: bytes, key_prefix: str) -> None:
    tx.connection.execute(
        insert(api_keys).values(firm_id=tx.firm_id, key_hash=key_hash, key_prefix=key_prefix)
    )


def get_firm(tx: TenantTx) -> FirmRecord:
    """The firm in scope, with the number of its current fee table version (if any)."""
    row = tx.connection.execute(
        select(
            firms.c.id,
            firms.c.name,
            firms.c.contact_email,
            firms.c.created_at,
            fee_table_versions.c.version,
        )
        .select_from(firms)
        .outerjoin(
            fee_table_versions,
            fee_table_versions.c.id == firms.c.current_fee_table_version_id,
        )
        .where(firms.c.id == tx.firm_id)
    ).one()
    return FirmRecord(
        id=row.id,
        name=row.name,
        contact_email=row.contact_email,
        created_at=row.created_at,
        fee_table_version=row.version,
    )


def firm_id_for_api_key(connection: Connection, key_hash: bytes) -> UUID | None:
    """The firm owning an active key with this hash, or None.

    Runs inside ``api_key_lookup_tx``, where row-level security shows only the matching key.
    """
    return connection.execute(
        select(api_keys.c.firm_id).where(
            api_keys.c.key_hash == key_hash, api_keys.c.revoked_at.is_(None)
        )
    ).scalar_one_or_none()


def webhook_secret_ciphertext(tx: TenantTx) -> bytes | None:
    """The encrypted webhook secret of the firm in scope, or None if there is no such firm.

    Row-level security confines this to the firm the transaction is scoped to, so a webhook
    scoped to firm A can never read firm B's secret.
    """
    return tx.connection.execute(
        select(firms.c.webhook_secret_ciphertext).where(firms.c.id == tx.firm_id)
    ).scalar_one_or_none()
