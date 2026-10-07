"""numbering: per-tenant formats of generated stock codes

Revision ID: 0007
Revises: 0006
Create Date: 2026-10-07

Tenant admins choose the pack and lot prefixes and the expiry group and unit markers (PK, LT, G, U by
default). A tenant without a row uses the defaults.
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE inventory.numbering (
            tenant_id  uuid        PRIMARY KEY,
            formats    jsonb       NOT NULL,
            version    integer     NOT NULL DEFAULT 1,
            updated_by text        NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS inventory.numbering")
