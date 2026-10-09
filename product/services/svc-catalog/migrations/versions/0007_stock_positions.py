"""stock positions: which facilities and stores hold stock (copy from inventory)

Revision ID: 0007
Revises: 0006
Create Date: 2026-10-10

Catalog refuses to deactivate a facility or store that still holds stock. Stock lives in inventory, so
catalog keeps a copy of how many stock items each position (facility, store) holds and how many transit
lines are on their way to it, from ``inventory.position_changed``. The inbox makes the consumer idempotent.
"""

from alembic import op
from wms_common.consumer import create_inbox_table, drop_inbox_table

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    create_inbox_table(op, "catalog")
    op.execute(
        """
        CREATE TABLE catalog.stock_positions (
            tenant_id   uuid        NOT NULL,
            facility_id uuid        NOT NULL,
            store_id    uuid        NOT NULL,
            stock_items integer     NOT NULL,
            in_transit  integer     NOT NULL,
            as_of       timestamptz NOT NULL,
            PRIMARY KEY (tenant_id, facility_id, store_id)
        )
        """
    )
    op.execute(
        "CREATE INDEX stock_positions_store_idx ON catalog.stock_positions (tenant_id, store_id) "
        "WHERE stock_items > 0 OR in_transit > 0"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS catalog.stock_positions")
    drop_inbox_table(op, "catalog")
