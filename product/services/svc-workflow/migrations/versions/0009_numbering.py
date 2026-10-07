"""numbering: per-tenant document number prefixes

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-07

Tenant admins choose the prefix of each kind of document number (RC, QC, IS, PR, TR by default). A tenant
without a row uses the defaults.
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE workflow.numbering (
            tenant_id  uuid        PRIMARY KEY,
            prefixes   jsonb       NOT NULL,
            version    integer     NOT NULL DEFAULT 1,
            updated_by text        NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS workflow.numbering")
