"""A firm's own language model settings, used instead of the server's when present.

One row per firm at most (the firm id is the primary key). The provider API key is never
stored in plain text: ``api_key_ciphertext`` is AES-256-GCM under ``SECRET_ENCRYPTION_KEY``,
bound to the firm id, exactly like the webhook secret. ``api_key_hint`` keeps only the last
four characters so the firm can tell which key is set.

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


UPGRADE = """
CREATE TABLE firm_llm_settings (
    firm_id             uuid PRIMARY KEY REFERENCES firms (id),
    model               text NOT NULL CHECK (length(model) BETWEEN 3 AND 200),
    base_url            text CHECK (base_url IS NULL OR length(base_url) <= 2000),
    api_key_ciphertext  bytea,
    api_key_hint        text CHECK (api_key_hint IS NULL OR length(api_key_hint) <= 8),
    output_mode         text NOT NULL DEFAULT 'auto'
                        CHECK (output_mode IN ('auto', 'tool', 'native', 'prompted')),
    temperature         double precision CHECK (temperature IS NULL OR temperature BETWEEN 0 AND 2),
    max_output_tokens   integer CHECK (max_output_tokens IS NULL OR max_output_tokens > 0),
    updated_at          timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE firm_llm_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE firm_llm_settings FORCE ROW LEVEL SECURITY;
CREATE POLICY firm_isolation ON firm_llm_settings
    USING (firm_id = (SELECT current_firm_id()))
    WITH CHECK (firm_id = (SELECT current_firm_id()));

GRANT SELECT, INSERT, UPDATE, DELETE ON firm_llm_settings TO t2p_app;
"""

DOWNGRADE = """
DROP TABLE firm_llm_settings;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
