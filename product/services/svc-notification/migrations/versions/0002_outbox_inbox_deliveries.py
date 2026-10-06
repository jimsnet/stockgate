"""outbox (commands it issues), inbox (idempotent consumption) and the delivery log

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-06
"""

from alembic import op
from wms_common.consumer import create_inbox_table, drop_inbox_table
from wms_common.outbox import create_outbox_table, drop_outbox_table

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    create_outbox_table(op, "notification")
    create_inbox_table(op, "notification")
    op.execute(
        """
        CREATE TABLE notification.deliveries (
            id          uuid PRIMARY KEY,
            tenant_id   uuid        NOT NULL,
            event_id    uuid        NOT NULL UNIQUE,
            template    text        NOT NULL,
            recipients  jsonb       NOT NULL,
            subject     text        NOT NULL,
            status      text        NOT NULL CHECK (status IN ('sent', 'failed')),
            error       text,
            created_at  timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX deliveries_tenant_created_idx ON notification.deliveries (tenant_id, created_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS notification.deliveries")
    drop_inbox_table(op, "notification")
    drop_outbox_table(op, "notification")
