"""Sending a proposal for signature and recording what the signing provider reports back.

Adds three statuses a proposal can reach after review is done: ``sent`` (out for signature),
``signed`` and ``declined``. A proposal is only ever sent once review is clear, so ``sent``
cannot coexist with an open review item; that is enforced in the service, not here, because it
depends on the review_items table.

``signing_events`` records each webhook the provider delivers, keyed uniquely on
``(firm_id, provider_event_id)`` so the same event delivered twice is stored once and applied
once (providers retry). The proposal's status is moved by the application after an event is
newly recorded, inside the same transaction.

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


UPGRADE = """
-- Widen the proposal status set. A proposal moves draft/needs_review -> sent -> signed/declined.
ALTER TABLE proposals DROP CONSTRAINT proposals_status_check;
ALTER TABLE proposals ADD CONSTRAINT proposals_status_check
    CHECK (status IN ('draft', 'needs_review', 'sent', 'signed', 'declined'));

-- ------------------------------------------------------------------------------ signing_events
-- One row per webhook the signing provider delivers. The unique key makes a replay a no-op:
-- the second INSERT of the same provider event does nothing, so the status moves once.
CREATE TABLE signing_events (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id             uuid NOT NULL,
    proposal_id         uuid NOT NULL,
    event               text NOT NULL CHECK (event IN ('signed', 'declined')),
    -- The provider's own id for this delivery, used to ignore a replay. When a provider sends
    -- none, the route derives a stable one from the signed body, so a byte-identical replay
    -- still collides here.
    provider_event_id   text NOT NULL CHECK (length(provider_event_id) BETWEEN 1 AND 200),
    signed_at           timestamptz NOT NULL,
    received_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (firm_id, provider_event_id),
    FOREIGN KEY (firm_id, proposal_id) REFERENCES proposals (firm_id, id)
);
CREATE INDEX signing_events_proposal ON signing_events (proposal_id);

-- ------------------------------------------------------------------------------ row-level security
ALTER TABLE signing_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE signing_events FORCE ROW LEVEL SECURITY;
CREATE POLICY firm_isolation ON signing_events
    USING (firm_id = (SELECT current_firm_id()))
    WITH CHECK (firm_id = (SELECT current_firm_id()));

-- ------------------------------------------------------------------------------ grants
-- Events are written once and never changed; the proposal's status column is already granted.
GRANT SELECT, INSERT ON signing_events TO t2p_app;
"""

DOWNGRADE = """
DROP TABLE signing_events;
ALTER TABLE proposals DROP CONSTRAINT proposals_status_check;
ALTER TABLE proposals ADD CONSTRAINT proposals_status_check
    CHECK (status IN ('draft', 'needs_review'));
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
