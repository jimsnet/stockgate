"""branding edits: optimistic concurrency version and last editor

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-06
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE platform.tenant_branding
            ADD COLUMN version    integer NOT NULL DEFAULT 1 CHECK (version >= 1),
            ADD COLUMN updated_by text
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE platform.tenant_branding DROP COLUMN updated_by, DROP COLUMN version")
