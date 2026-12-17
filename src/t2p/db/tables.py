"""Table definitions used to build queries (SQLAlchemy Core, no ORM).

The schema itself, including row-level security and grants, is created by the migrations in
``t2p/db/migrations``. A test checks that these definitions match the migrated database.
"""

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Integer,
    LargeBinary,
    MetaData,
    Table,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

firms = Table(
    "firms",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("name", Text, nullable=False),
    Column("contact_email", Text, nullable=False),
    Column("webhook_secret_ciphertext", LargeBinary, nullable=False),
    Column("current_fee_table_version_id", Uuid, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

api_keys = Table(
    "api_keys",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("firm_id", Uuid, nullable=False),
    Column("key_hash", LargeBinary, nullable=False),
    Column("key_prefix", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("revoked_at", DateTime(timezone=True), nullable=True),
)

fee_table_versions = Table(
    "fee_table_versions",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("firm_id", Uuid, nullable=False),
    Column("version", Integer, nullable=False),
    Column("content_hash", Text, nullable=False),
    Column("row_count", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

fee_table_rows = Table(
    "fee_table_rows",
    metadata,
    Column("firm_id", Uuid, nullable=False),
    Column("version_id", Uuid, primary_key=True),
    Column("position", Integer, primary_key=True),
    Column("code", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("unit_price", BigInteger, nullable=False),
    Column("rule", Text, nullable=False),
    Column("rule_params", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("quantity_hint", Text, nullable=True),
)
