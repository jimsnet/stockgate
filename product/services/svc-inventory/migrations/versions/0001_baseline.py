"""baseline: transactional outbox

Revision ID: 0001
Revises:
Create Date: 2026-10-06
"""

from alembic import op
from wms_common.outbox import create_outbox_table, drop_outbox_table

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    create_outbox_table(op, "inventory")


def downgrade() -> None:
    drop_outbox_table(op, "inventory")
