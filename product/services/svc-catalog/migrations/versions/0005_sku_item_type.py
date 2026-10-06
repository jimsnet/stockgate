"""product type on SKUs: raw material, semi-finished or finished product

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-07

Raw materials come from suppliers; semi-finished and finished products are made from them by recipes.
Existing SKUs become raw materials.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE catalog.skus ADD COLUMN item_type text NOT NULL DEFAULT 'raw_material' "
        "CHECK (item_type IN ('raw_material', 'semi_finished', 'finished'))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE catalog.skus DROP COLUMN IF EXISTS item_type")
