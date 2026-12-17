"""Table definitions used to build queries (SQLAlchemy Core, no ORM).

The schema itself, including row-level security and grants, is created by the migrations in
``t2p/db/migrations``. A test checks that these definitions match the migrated database.
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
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

proposals = Table(
    "proposals",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("firm_id", Uuid, nullable=False),
    Column("fee_table_version_id", Uuid, nullable=False),
    Column("status", Text, nullable=False),
    Column("client_name", Text, nullable=True),
    Column("transcript", Text, nullable=False),
    Column("transcript_fingerprint", Text, nullable=False),
    Column("extraction", JSONB, nullable=False),
    Column("transcript_simhash", BigInteger, nullable=True),
    Column("revision", Integer, nullable=False, server_default=text("1")),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

proposal_lines = Table(
    "proposal_lines",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("firm_id", Uuid, nullable=False),
    Column("proposal_id", Uuid, nullable=False),
    Column("fee_table_position", Integer, nullable=False),
    Column("code", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("unit_price", BigInteger, nullable=False),
    Column("rule", Text, nullable=False),
    Column("rule_params", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("quantity", Integer, nullable=False),
    Column("line_total", BigInteger, nullable=False),
    Column("evidence", Text, nullable=True),
    Column("source", Text, nullable=False),
)

review_items = Table(
    "review_items",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("firm_id", Uuid, nullable=False),
    Column("proposal_id", Uuid, nullable=False),
    Column("position", Integer, nullable=False),
    Column("kind", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("evidence", Text, nullable=False),
    Column("resolution_note", Text, nullable=True),
    Column("resolved_at", DateTime(timezone=True), nullable=True),
)

import_batches = Table(
    "import_batches",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("firm_id", Uuid, nullable=False),
    Column("label", Text, nullable=False),
    Column("item_count", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

import_items = Table(
    "import_items",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("firm_id", Uuid, nullable=False),
    Column("batch_id", Uuid, nullable=False),
    Column("position", Integer, nullable=False),
    Column("reference", Text, nullable=True),
    Column("transcript", Text, nullable=False),
    Column("transcript_fingerprint", Text, nullable=False),
    Column("transcript_simhash", BigInteger, nullable=False),
    Column("state", Text, nullable=False),
    Column("outcome", Text, nullable=True),
    Column("reason", Text, nullable=True),
    Column("proposal_id", Uuid, nullable=True),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("force", Boolean, nullable=False, server_default=text("false")),
    Column("lease_expires_at", DateTime(timezone=True), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

signing_events = Table(
    "signing_events",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("firm_id", Uuid, nullable=False),
    Column("proposal_id", Uuid, nullable=False),
    Column("event", Text, nullable=False),
    Column("provider_event_id", Text, nullable=False),
    Column("signed_at", DateTime(timezone=True), nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)
