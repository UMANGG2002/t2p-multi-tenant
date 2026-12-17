"""Arrange test data directly in the database, as the schema owner.

The owner bypasses row-level security, so these helpers can create rows for any firm. Tests
then look at that data through the runtime role to check what each firm can see.
"""

import hashlib
import secrets
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import Engine, text


@dataclass(frozen=True)
class SeededFirm:
    id: UUID
    api_key_hash: bytes
    fee_table_version_id: UUID


def seed_firm(engine: Engine, *, name: str = "Test Firm") -> SeededFirm:
    """A firm with one API key and a current fee table version holding two rows."""
    firm_id, version_id = uuid4(), uuid4()
    key_hash = hashlib.sha256(secrets.token_bytes(32)).digest()

    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO firms (id, name, contact_email, webhook_secret_ciphertext) "
                "VALUES (:id, :name, 'owner@firm.example', '\\x00'::bytea)"
            ),
            {"id": firm_id, "name": name},
        )
        connection.execute(
            text("INSERT INTO api_keys (firm_id, key_hash, key_prefix) VALUES (:f, :h, 't2p_')"),
            {"f": firm_id, "h": key_hash},
        )
        connection.execute(
            text(
                "INSERT INTO fee_table_versions (id, firm_id, version, content_hash, row_count) "
                "VALUES (:id, :f, 1, repeat('0', 64), 2)"
            ),
            {"id": version_id, "f": firm_id},
        )
        connection.execute(
            text(
                "INSERT INTO fee_table_rows "
                "(firm_id, version_id, position, code, name, unit_price, rule, rule_params) "
                "VALUES (:f, :v, 0, 'A', 'Service A', 100, 'per_unit', '{}'), "
                "       (:f, :v, 1, 'B', 'Service B', 200, 'per_unit_after_free', "
                "        '{\"free_units\": 1}')"
            ),
            {"f": firm_id, "v": version_id},
        )
        connection.execute(
            text("UPDATE firms SET current_fee_table_version_id = :v WHERE id = :f"),
            {"f": firm_id, "v": version_id},
        )

    return SeededFirm(id=firm_id, api_key_hash=key_hash, fee_table_version_id=version_id)
