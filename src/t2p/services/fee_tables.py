"""Replacing and reading a firm's fee table."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Engine

from t2p.db import tenant_tx
from t2p.domain.fee_table import FeeTable
from t2p.repositories import fee_tables as repository
from t2p.repositories.fee_tables import StoredFeeTable


@dataclass(frozen=True)
class ReplaceResult:
    stored: StoredFeeTable
    changed: bool  # False when the new table was identical to the current one


def replace_fee_table(engine: Engine, firm_id: UUID, table: FeeTable) -> ReplaceResult:
    """Make ``table`` the firm's current fee table, as one all-or-nothing write.

    A table identical to the current one is not a change, so no new version is created.
    Earlier versions are never modified: proposals priced from them stay traceable.
    """
    with tenant_tx(engine, firm_id) as tx:
        current_id = repository.lock_current_version_id(tx)
        if current_id is not None:
            current = repository.get_by_id(tx, current_id)
            if current is not None and current.content_hash == table.content_hash():
                return ReplaceResult(stored=current, changed=False)

        version_id = repository.insert_version(
            tx, version=repository.next_version_number(tx), table=table
        )
        repository.set_current_version(tx, version_id)
        stored = repository.get_by_id(tx, version_id)

    assert stored is not None  # written in this same transaction
    return ReplaceResult(stored=stored, changed=True)


def get_current_fee_table(engine: Engine, firm_id: UUID) -> StoredFeeTable | None:
    with tenant_tx(engine, firm_id) as tx:
        return repository.get_current(tx)


def get_fee_table_version(engine: Engine, firm_id: UUID, version: int) -> StoredFeeTable | None:
    with tenant_tx(engine, firm_id) as tx:
        return repository.get_by_number(tx, version)
