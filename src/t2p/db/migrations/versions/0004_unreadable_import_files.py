"""Let an import record a file that has no readable text.

A delivery can hold an empty file, a PDF or a file in an unknown encoding. Each still
becomes an item, recorded as failed with its reason, so the person can see which file to fix;
such an item has no transcript text, which 0003's length check did not allow.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE import_items DROP CONSTRAINT import_items_transcript_check")
    # Only an item that failed may lack text; everything that will be priced has some.
    op.execute(
        "ALTER TABLE import_items ADD CONSTRAINT import_items_text_unless_failed "
        "CHECK (length(transcript) >= 1 OR state = 'failed')"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE import_items DROP CONSTRAINT import_items_text_unless_failed")
    op.execute(
        "ALTER TABLE import_items ADD CONSTRAINT import_items_transcript_check "
        "CHECK (length(transcript) >= 1)"
    )
