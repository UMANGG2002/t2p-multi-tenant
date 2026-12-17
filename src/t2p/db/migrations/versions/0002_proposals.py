"""Proposals, their priced lines, and their review items.

A proposal is pinned to the fee table version it was priced from, and each line keeps its own
copy of the code, name, unit price and rule. Changing the fee table later never touches an
existing proposal (see docs/decisions/0009-proposals.md).

Each line's total is computed by application code (``price_line``) when its quantity is set,
and stored, so reports can add totals up in SQL without repeating the pricing rules there.

Same isolation as 0001: forced row-level security, composite (firm_id, id) foreign keys, and
the runtime role gets only the statements it needs.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


UPGRADE = """
-- ------------------------------------------------------------------------------ proposals
CREATE TABLE proposals (
    id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id                 uuid NOT NULL REFERENCES firms (id),
    fee_table_version_id    uuid NOT NULL,
    status                  text NOT NULL CHECK (status IN ('draft', 'needs_review')),
    client_name             text CHECK (client_name IS NULL OR length(client_name) >= 1),
    transcript              text NOT NULL CHECK (length(transcript) >= 1),
    -- Identifies the call, so the same transcript sent again finds this proposal (see 0009).
    transcript_fingerprint  text NOT NULL CHECK (length(transcript_fingerprint) = 64),
    -- How the extraction was made: model, prompt version, attempts, tokens, raw answer.
    extraction              jsonb NOT NULL CHECK (jsonb_typeof(extraction) = 'object'),
    -- Goes up by one on every change, so an editor can detect a concurrent edit.
    revision                integer NOT NULL DEFAULT 1 CHECK (revision >= 1),
    created_at              timestamptz NOT NULL DEFAULT now(),
    updated_at              timestamptz NOT NULL DEFAULT now(),
    UNIQUE (firm_id, id),
    UNIQUE (firm_id, transcript_fingerprint),
    FOREIGN KEY (firm_id, fee_table_version_id) REFERENCES fee_table_versions (firm_id, id)
);
-- Newest first listing, optionally by status.
CREATE INDEX proposals_firm_created ON proposals (firm_id, created_at DESC, id DESC);
CREATE INDEX proposals_firm_status_created
    ON proposals (firm_id, status, created_at DESC, id DESC);

-- ------------------------------------------------------------------------------ proposal_lines
CREATE TABLE proposal_lines (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id             uuid NOT NULL,
    proposal_id         uuid NOT NULL,
    -- Where the service sits in the pinned fee table, so lines keep the firm's own order.
    fee_table_position  integer NOT NULL CHECK (fee_table_position >= 0),
    -- Copied from the fee table row when the line was made; never re-read from the fee table.
    code                text NOT NULL,
    name                text NOT NULL,
    unit_price          bigint NOT NULL CHECK (unit_price >= 0),
    rule                text NOT NULL,
    rule_params         jsonb NOT NULL DEFAULT '{}'::jsonb
                        CHECK (jsonb_typeof(rule_params) = 'object'),
    quantity            integer NOT NULL CHECK (quantity >= 1),
    line_total          bigint NOT NULL CHECK (line_total >= 0),
    evidence            text,
    source              text NOT NULL CHECK (source IN ('extracted', 'added')),
    UNIQUE (proposal_id, code),
    UNIQUE (proposal_id, fee_table_position),
    FOREIGN KEY (firm_id, proposal_id) REFERENCES proposals (firm_id, id) ON DELETE CASCADE
);
CREATE INDEX proposal_lines_proposal ON proposal_lines (proposal_id);

-- ------------------------------------------------------------------------------ review_items
CREATE TABLE review_items (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id           uuid NOT NULL,
    proposal_id       uuid NOT NULL,
    position          integer NOT NULL CHECK (position >= 0),
    kind              text NOT NULL CHECK (length(kind) >= 1),
    reason            text NOT NULL CHECK (length(reason) >= 1),
    evidence          text NOT NULL,
    resolution_note   text CHECK (resolution_note IS NULL OR length(resolution_note) >= 1),
    resolved_at       timestamptz,
    UNIQUE (proposal_id, position),
    FOREIGN KEY (firm_id, proposal_id) REFERENCES proposals (firm_id, id) ON DELETE CASCADE,
    -- Resolved means both a note and a time; open means neither.
    CHECK ((resolution_note IS NULL) = (resolved_at IS NULL))
);
CREATE INDEX review_items_proposal ON review_items (proposal_id);

-- ------------------------------------------------------------------------------ row-level security
ALTER TABLE proposals ENABLE ROW LEVEL SECURITY;
ALTER TABLE proposals FORCE ROW LEVEL SECURITY;
CREATE POLICY firm_isolation ON proposals
    USING (firm_id = (SELECT current_firm_id()))
    WITH CHECK (firm_id = (SELECT current_firm_id()));

ALTER TABLE proposal_lines ENABLE ROW LEVEL SECURITY;
ALTER TABLE proposal_lines FORCE ROW LEVEL SECURITY;
CREATE POLICY firm_isolation ON proposal_lines
    USING (firm_id = (SELECT current_firm_id()))
    WITH CHECK (firm_id = (SELECT current_firm_id()));

ALTER TABLE review_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE review_items FORCE ROW LEVEL SECURITY;
CREATE POLICY firm_isolation ON review_items
    USING (firm_id = (SELECT current_firm_id()))
    WITH CHECK (firm_id = (SELECT current_firm_id()));

-- ------------------------------------------------------------------------------ grants
-- A line's price snapshot (code, name, unit_price, rule) can never be updated, only its
-- quantity and the total computed from it. Proposals themselves are never deleted.
GRANT SELECT, INSERT ON proposals TO t2p_app;
GRANT UPDATE (status, revision, updated_at) ON proposals TO t2p_app;
GRANT SELECT, INSERT, DELETE ON proposal_lines TO t2p_app;
GRANT UPDATE (quantity, line_total) ON proposal_lines TO t2p_app;
GRANT SELECT, INSERT ON review_items TO t2p_app;
GRANT UPDATE (resolution_note, resolved_at) ON review_items TO t2p_app;
"""

DOWNGRADE = """
DROP TABLE review_items;
DROP TABLE proposal_lines;
DROP TABLE proposals;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
