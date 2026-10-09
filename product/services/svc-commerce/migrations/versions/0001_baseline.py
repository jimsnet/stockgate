"""baseline: transactional outbox, consumer inbox, document counters

Revision ID: 0001
Revises:
Create Date: 2026-10-09
"""

from alembic import op
from wms_common.consumer import create_inbox_table, drop_inbox_table
from wms_common.outbox import create_outbox_table, drop_outbox_table

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    create_outbox_table(op, "commerce")
    create_inbox_table(op, "commerce")
    op.execute(
        """
        CREATE TABLE commerce.code_counters (
            tenant_id uuid NOT NULL,
            name text NOT NULL,
            value bigint NOT NULL,
            PRIMARY KEY (tenant_id, name)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS commerce.code_counters")
    drop_inbox_table(op, "commerce")
    drop_outbox_table(op, "commerce")
