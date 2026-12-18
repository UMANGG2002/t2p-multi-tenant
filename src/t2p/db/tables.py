"""Table definitions used to build queries (SQLAlchemy Core, no ORM).

The schema itself, including row-level security and grants, is created by the migrations in
``t2p/db/migrations``. A test checks that these definitions match the migrated database.
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Double,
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

firm_llm_settings = Table(
    "firm_llm_settings",
    metadata,
    Column("firm_id", Uuid, primary_key=True),
    Column("model", Text, nullable=False),
    Column("base_url", Text, nullable=True),
    Column("api_key_ciphertext", LargeBinary, nullable=True),
    Column("api_key_hint", Text, nullable=True),
    Column("output_mode", Text, nullable=False, server_default=text("'auto'")),
    Column("temperature", Double, nullable=True),
    Column("max_output_tokens", Integer, nullable=True),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

eval_mappings = Table(
    "eval_mappings",
    metadata,
    Column("firm_id", Uuid, primary_key=True),
    Column("fee_table_version", Integer, primary_key=True),
    Column("suggested", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("chosen", JSONB, nullable=True),
    Column("suggestion_error", Text, nullable=True),
    Column("carried_from", Integer, nullable=True),
    Column("approved_at", DateTime(timezone=True), nullable=True),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

eval_services = Table(
    "eval_services",
    metadata,
    Column("firm_id", Uuid, primary_key=True),
    Column("key", Text, primary_key=True),
    Column("label", Text, nullable=False),
    Column("unit", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

eval_cases = Table(
    "eval_cases",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("firm_id", Uuid, nullable=False),
    Column("name", Text, nullable=False),
    Column("source", Text, nullable=False),
    Column("tag", Text, nullable=False),
    Column("description", Text, nullable=True),
    Column("transcript", Text, nullable=True),
    Column("definition", JSONB, nullable=False),
    Column("version", Integer, nullable=False, server_default=text("1")),
    Column("generated_by", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

eval_runs = Table(
    "eval_runs",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("firm_id", Uuid, nullable=False),
    Column("kind", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("prompt_version", Text, nullable=False),
    Column("judge_version", Text, nullable=True),
    Column("code_version", Text, nullable=False),
    Column("fee_table_version", Integer, nullable=False),
    Column("mapping_fingerprint", Text, nullable=False),
    Column("label", Text, nullable=True),
    Column("case_names", JSONB, nullable=False),
    Column("case_count", Integer, nullable=False),
    Column("passed_count", Integer, nullable=False, server_default=text("0")),
    Column("failed_count", Integer, nullable=False, server_default=text("0")),
    Column("errored_count", Integer, nullable=False, server_default=text("0")),
    Column("metrics", JSONB, nullable=True),
    Column("error", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("finished_at", DateTime(timezone=True), nullable=True),
    Column("heartbeat_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

eval_case_results = Table(
    "eval_case_results",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=func.gen_random_uuid()),
    Column("firm_id", Uuid, nullable=False),
    Column("run_id", Uuid, nullable=False),
    Column("position", Integer, nullable=False),
    Column("case_name", Text, nullable=False),
    Column("case_tag", Text, nullable=False),
    Column("case_source", Text, nullable=False),
    Column("case_version", Integer, nullable=False),
    Column("outcome", Text, nullable=False),
    Column("result", JSONB, nullable=False),
    Column("duration_ms", Integer, nullable=False, server_default=text("0")),
    Column("classification", Text, nullable=True),
    Column("inbox_status", Text, nullable=False, server_default=text("'none'")),
    Column("note", Text, nullable=True),
    Column("triaged_at", DateTime(timezone=True), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)
