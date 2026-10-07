"""manufacture date of stock items

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-07

The date the supplier made the goods, as given on receipt. Units serialised from a pack keep the pack's.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE inventory.stock_items ADD COLUMN manufacture_date date, "
        "ADD CONSTRAINT stock_items_made_before_expiry "
        "CHECK (manufacture_date IS NULL OR expiry_date IS NULL OR manufacture_date <= expiry_date)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE inventory.stock_items DROP COLUMN IF EXISTS manufacture_date")
