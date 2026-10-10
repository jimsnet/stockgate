"""deliveries may be 'skipped': a notification found nobody to mail

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-10
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE notification.deliveries DROP CONSTRAINT IF EXISTS deliveries_status_check")
    op.execute(
        "ALTER TABLE notification.deliveries ADD CONSTRAINT deliveries_status_check "
        "CHECK (status IN ('sent', 'failed', 'skipped'))"
    )


def downgrade() -> None:
    op.execute("DELETE FROM notification.deliveries WHERE status = 'skipped'")
    op.execute("ALTER TABLE notification.deliveries DROP CONSTRAINT IF EXISTS deliveries_status_check")
    op.execute(
        "ALTER TABLE notification.deliveries ADD CONSTRAINT deliveries_status_check "
        "CHECK (status IN ('sent', 'failed'))"
    )
