"""Tenancy foundation: runtime role, firms, API keys, fee table versions and rows.

Isolation is enforced three ways (see docs/decisions/0004-database-and-isolation.md):

1. Row-level security on every firm-owned table, forced even for the table owner, comparing
   each row's firm_id with the transaction setting app.firm_id.
2. Composite foreign keys (firm_id, id), so a child row cannot point at another firm's parent
   even if row-level security were bypassed.
3. The runtime role t2p_app is not a superuser, cannot bypass row-level security, owns
   nothing, and has no UPDATE or DELETE on fee table history.

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


UPGRADE = """
-- Runtime role. Roles are cluster-wide, so another database may already have created it.
-- It gets LOGIN and its password from the migrate command, never from this file.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 't2p_app') THEN
        CREATE ROLE t2p_app NOLOGIN;
    END IF;
END
$$;
-- Always (re)set the safe attributes, so a pre-existing role cannot keep a dangerous one.
ALTER ROLE t2p_app NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION;

GRANT USAGE ON SCHEMA public TO t2p_app;

-- The firm in scope for this transaction, or NULL when none is set. NULLIF matters: after a
-- SET LOCAL ends, the setting reads as '' (not NULL) on that connection, and ''::uuid errors.
CREATE FUNCTION current_firm_id() RETURNS uuid
    LANGUAGE sql STABLE
    AS $$ SELECT NULLIF(current_setting('app.firm_id', true), '')::uuid $$;

-- The hash of the API key presented with this request, or NULL.
CREATE FUNCTION current_api_key_hash() RETURNS bytea
    LANGUAGE sql STABLE
    AS $$ SELECT decode(NULLIF(current_setting('app.api_key_hash', true), ''), 'hex') $$;

GRANT EXECUTE ON FUNCTION current_firm_id(), current_api_key_hash() TO t2p_app;

-- ------------------------------------------------------------------------------ firms
CREATE TABLE firms (
    id                           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name                         text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
    contact_email                text NOT NULL CHECK (length(contact_email) BETWEEN 3 AND 320),
    webhook_secret_ciphertext    bytea NOT NULL,
    current_fee_table_version_id uuid,
    created_at                   timestamptz NOT NULL DEFAULT now()
);

-- ------------------------------------------------------------------------------ api_keys
CREATE TABLE api_keys (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id     uuid NOT NULL REFERENCES firms (id),
    key_hash    bytea NOT NULL UNIQUE CHECK (length(key_hash) = 32),
    key_prefix  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    revoked_at  timestamptz
);
CREATE INDEX api_keys_firm_id ON api_keys (firm_id);

-- ------------------------------------------------------------------------------ fee tables
-- Each PUT creates a new version. Versions and their rows are never updated or deleted,
-- so a proposal priced from version N can always be traced back to it.
CREATE TABLE fee_table_versions (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id       uuid NOT NULL REFERENCES firms (id),
    version       integer NOT NULL CHECK (version >= 1),
    content_hash  text NOT NULL CHECK (length(content_hash) = 64),
    row_count     integer NOT NULL CHECK (row_count >= 0),
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (firm_id, version),
    UNIQUE (firm_id, id)
);

CREATE TABLE fee_table_rows (
    firm_id        uuid NOT NULL,
    version_id     uuid NOT NULL,
    position       integer NOT NULL CHECK (position >= 0),
    code           text NOT NULL,
    name           text NOT NULL,
    unit_price     bigint NOT NULL CHECK (unit_price >= 0),
    rule           text NOT NULL,
    rule_params    jsonb NOT NULL DEFAULT '{}'::jsonb
                   CHECK (jsonb_typeof(rule_params) = 'object'),
    quantity_hint  text,
    PRIMARY KEY (version_id, position),
    UNIQUE (version_id, code),
    FOREIGN KEY (firm_id, version_id) REFERENCES fee_table_versions (firm_id, id)
);

-- A firm's current version must be one of its own versions.
ALTER TABLE firms
    ADD CONSTRAINT firms_current_version_is_own
    FOREIGN KEY (id, current_fee_table_version_id)
    REFERENCES fee_table_versions (firm_id, id);

-- ------------------------------------------------------------------------------ row-level security
ALTER TABLE firms ENABLE ROW LEVEL SECURITY;
ALTER TABLE firms FORCE ROW LEVEL SECURITY;
CREATE POLICY firm_isolation ON firms
    USING (id = (SELECT current_firm_id()))
    WITH CHECK (id = (SELECT current_firm_id()));

ALTER TABLE api_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE api_keys FORCE ROW LEVEL SECURITY;
CREATE POLICY firm_isolation ON api_keys
    USING (firm_id = (SELECT current_firm_id()))
    WITH CHECK (firm_id = (SELECT current_firm_id()));
-- Before the firm is known, a request may read only the key row matching the key it presented.
CREATE POLICY lookup_by_presented_key ON api_keys FOR SELECT
    USING (key_hash = (SELECT current_api_key_hash()));

ALTER TABLE fee_table_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE fee_table_versions FORCE ROW LEVEL SECURITY;
CREATE POLICY firm_isolation ON fee_table_versions
    USING (firm_id = (SELECT current_firm_id()))
    WITH CHECK (firm_id = (SELECT current_firm_id()));

ALTER TABLE fee_table_rows ENABLE ROW LEVEL SECURITY;
ALTER TABLE fee_table_rows FORCE ROW LEVEL SECURITY;
CREATE POLICY firm_isolation ON fee_table_rows
    USING (firm_id = (SELECT current_firm_id()))
    WITH CHECK (firm_id = (SELECT current_firm_id()));

-- ------------------------------------------------------------------------------ grants
-- Least privilege: only the statements the application needs, column by column for UPDATE.
GRANT SELECT, INSERT ON firms TO t2p_app;
GRANT UPDATE (current_fee_table_version_id) ON firms TO t2p_app;
GRANT SELECT, INSERT ON api_keys TO t2p_app;
GRANT UPDATE (revoked_at) ON api_keys TO t2p_app;
GRANT SELECT, INSERT ON fee_table_versions TO t2p_app;
GRANT SELECT, INSERT ON fee_table_rows TO t2p_app;
"""

DOWNGRADE = """
DROP TABLE fee_table_rows;
ALTER TABLE firms DROP CONSTRAINT firms_current_version_is_own;
DROP TABLE fee_table_versions;
DROP TABLE api_keys;
DROP TABLE firms;
DROP FUNCTION current_api_key_hash();
DROP FUNCTION current_firm_id();
REVOKE USAGE ON SCHEMA public FROM t2p_app;
-- The role is cluster-wide and may be used by other databases, so it is left in place.
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
