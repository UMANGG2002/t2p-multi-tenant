"""Fee table versions and their rows. Versions are append-only: written once, never changed."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, insert, select, update

from t2p.db import TenantTx
from t2p.db.tables import fee_table_rows, fee_table_versions, firms
from t2p.domain.fee_table import FeeTable, FeeTableRow


@dataclass(frozen=True)
class StoredFeeTable:
    """One saved version of a firm's fee table."""

    version_id: UUID
    version: int
    content_hash: str
    created_at: datetime
    table: FeeTable


def lock_current_version_id(tx: TenantTx) -> UUID | None:
    """Lock the firm's row for the rest of the transaction and return its current version id.

    Two fee table writes for the same firm then run one after the other, so version numbers
    never collide and "is this a change?" is answered against the latest table.
    """
    return tx.connection.execute(
        select(firms.c.current_fee_table_version_id)
        .where(firms.c.id == tx.firm_id)
        .with_for_update()
    ).scalar_one()


def next_version_number(tx: TenantTx) -> int:
    highest = tx.connection.execute(
        select(func.max(fee_table_versions.c.version)).where(
            fee_table_versions.c.firm_id == tx.firm_id
        )
    ).scalar_one()
    return (highest or 0) + 1


def insert_version(tx: TenantTx, *, version: int, table: FeeTable) -> UUID:
    version_id: UUID = tx.connection.execute(
        insert(fee_table_versions)
        .values(
            firm_id=tx.firm_id,
            version=version,
            content_hash=table.content_hash(),
            row_count=len(table.rows),
        )
        .returning(fee_table_versions.c.id)
    ).scalar_one()

    if table.rows:
        tx.connection.execute(
            insert(fee_table_rows),
            [
                {
                    "firm_id": tx.firm_id,
                    "version_id": version_id,
                    "position": position,
                    "code": row.code,
                    "name": row.name,
                    "unit_price": row.unit_price,
                    "rule": row.pricing.rule,
                    "rule_params": row.pricing.model_dump(exclude={"rule"}),
                    "quantity_hint": row.quantity_hint,
                }
                for position, row in enumerate(table.rows)
            ],
        )
    return version_id


def set_current_version(tx: TenantTx, version_id: UUID) -> None:
    tx.connection.execute(
        update(firms)
        .where(firms.c.id == tx.firm_id)
        .values(current_fee_table_version_id=version_id)
    )


def get_by_id(tx: TenantTx, version_id: UUID) -> StoredFeeTable | None:
    return _load(tx, fee_table_versions.c.id == version_id)


def get_by_number(tx: TenantTx, version: int) -> StoredFeeTable | None:
    return _load(tx, fee_table_versions.c.version == version)


def get_current(tx: TenantTx) -> StoredFeeTable | None:
    current_id = tx.connection.execute(
        select(firms.c.current_fee_table_version_id).where(firms.c.id == tx.firm_id)
    ).scalar_one()
    return None if current_id is None else get_by_id(tx, current_id)


def _load(tx: TenantTx, condition: object) -> StoredFeeTable | None:
    header = tx.connection.execute(
        select(fee_table_versions).where(
            fee_table_versions.c.firm_id == tx.firm_id,
            condition,  # pyright: ignore[reportArgumentType]
        )
    ).one_or_none()
    if header is None:
        return None

    rows = tx.connection.execute(
        select(fee_table_rows)
        .where(fee_table_rows.c.version_id == header.id)
        .order_by(fee_table_rows.c.position)
    ).all()
    table = FeeTable(
        rows=tuple(
            FeeTableRow.model_validate(
                {
                    "code": row.code,
                    "name": row.name,
                    "unit_price": row.unit_price,
                    "pricing": {"rule": row.rule, **row.rule_params},
                    "quantity_hint": row.quantity_hint,
                }
            )
            for row in rows
        )
    )
    return StoredFeeTable(
        version_id=header.id,
        version=header.version,
        content_hash=header.content_hash,
        created_at=header.created_at,
        table=table,
    )
