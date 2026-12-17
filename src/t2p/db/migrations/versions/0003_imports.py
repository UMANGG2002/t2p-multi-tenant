"""Batch imports: a queue of transcripts worked through one at a time.

A batch holds many transcripts; each is an item with its own outcome, so one bad transcript
never fails the rest. Workers take items with ``FOR UPDATE SKIP LOCKED``, so several can run
at once without two of them doing the same item.

Also adds ``transcript_simhash`` to proposals: a fingerprint that stays close under small
edits, used to spot near-duplicate calls (see docs/decisions/0010-batch-imports.md).

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


UPGRADE = """
-- A 64-bit simhash of the transcript's words: two near-identical calls differ in few bits.
-- Null means "made before this column existed"; those are skipped when looking for near
-- duplicates rather than guessed at.
ALTER TABLE proposals ADD COLUMN transcript_simhash bigint;
GRANT UPDATE (status, revision, updated_at) ON proposals TO t2p_app;

-- ------------------------------------------------------------------------------ import_batches
CREATE TABLE import_batches (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id         uuid NOT NULL REFERENCES firms (id),
    label           text NOT NULL CHECK (length(label) BETWEEN 1 AND 200),
    item_count      integer NOT NULL CHECK (item_count >= 1),
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (firm_id, id)
);
CREATE INDEX import_batches_firm_created ON import_batches (firm_id, created_at DESC, id DESC);

-- ------------------------------------------------------------------------------ import_items
CREATE TABLE import_items (
    id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id                 uuid NOT NULL,
    batch_id                uuid NOT NULL,
    position                integer NOT NULL CHECK (position >= 0),
    -- The caller's own name for this transcript (a filename, a CRM id), shown in results.
    reference               text CHECK (reference IS NULL OR length(reference) BETWEEN 1 AND 200),
    transcript              text NOT NULL CHECK (length(transcript) >= 1),
    transcript_fingerprint  text NOT NULL CHECK (length(transcript_fingerprint) = 64),
    transcript_simhash      bigint NOT NULL,
    state                   text NOT NULL
                            CHECK (state IN ('queued', 'working', 'done', 'skipped', 'failed')),
    -- Why an item was skipped or how it failed; null while queued or done.
    outcome                 text,
    reason                  text,
    -- The proposal this item produced, or the one it duplicates.
    proposal_id             uuid,
    attempts                integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    -- Process this item even if it looks like a near duplicate of an earlier call.
    force                   boolean NOT NULL DEFAULT false,
    -- While 'working': when the lease runs out and another worker may take the item over.
    lease_expires_at        timestamptz,
    created_at              timestamptz NOT NULL DEFAULT now(),
    updated_at              timestamptz NOT NULL DEFAULT now(),
    UNIQUE (batch_id, position),
    FOREIGN KEY (firm_id, batch_id) REFERENCES import_batches (firm_id, id) ON DELETE CASCADE,
    FOREIGN KEY (firm_id, proposal_id) REFERENCES proposals (firm_id, id),
    -- A lease belongs to 'working' and nothing else.
    CHECK ((state = 'working') = (lease_expires_at IS NOT NULL)),
    -- An item that is finished badly always says why.
    CHECK ((state IN ('skipped', 'failed')) = (outcome IS NOT NULL))
);
CREATE INDEX import_items_batch ON import_items (batch_id, position);
-- The queue: the oldest waiting item first, across every batch of a firm.
CREATE INDEX import_items_queue ON import_items (firm_id, created_at, position)
    WHERE state IN ('queued', 'working');

-- ------------------------------------------------------------------------------ the dispatcher
-- A worker must find which firms have waiting items before it can enter a firm's scope, but
-- a query across firms is exactly what row-level security forbids. This function returns firm
-- ids and nothing else: no transcripts, no counts, no client data. It is the only way the
-- application role can look across firms, and it is read-only.
CREATE FUNCTION firms_with_queued_imports() RETURNS SETOF uuid
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
    AS $$
        SELECT DISTINCT firm_id FROM import_items
        WHERE state = 'queued' OR (state = 'working' AND lease_expires_at < now())
    $$;
REVOKE EXECUTE ON FUNCTION firms_with_queued_imports() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION firms_with_queued_imports() TO t2p_app;

-- ------------------------------------------------------------------------------ row-level security
ALTER TABLE import_batches ENABLE ROW LEVEL SECURITY;
ALTER TABLE import_batches FORCE ROW LEVEL SECURITY;
CREATE POLICY firm_isolation ON import_batches
    USING (firm_id = (SELECT current_firm_id()))
    WITH CHECK (firm_id = (SELECT current_firm_id()));

ALTER TABLE import_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE import_items FORCE ROW LEVEL SECURITY;
CREATE POLICY firm_isolation ON import_items
    USING (firm_id = (SELECT current_firm_id()))
    WITH CHECK (firm_id = (SELECT current_firm_id()));

-- ------------------------------------------------------------------------------ grants
-- A batch and an item's transcript are written once and never rewritten; only an item's
-- progress columns change as a worker moves it along.
GRANT SELECT, INSERT ON import_batches TO t2p_app;
GRANT SELECT, INSERT ON import_items TO t2p_app;
GRANT UPDATE (state, outcome, reason, proposal_id, attempts, force, lease_expires_at, updated_at)
    ON import_items TO t2p_app;
"""

DOWNGRADE = """
DROP FUNCTION firms_with_queued_imports();
DROP TABLE import_items;
DROP TABLE import_batches;
ALTER TABLE proposals DROP COLUMN transcript_simhash;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
