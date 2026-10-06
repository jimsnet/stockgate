"""GTIN (barcode number) on SKUs

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-07

A supplier's GS1 label carries the GTIN of the product; storing it on the SKU lets a scanned label find the
SKU when goods are received. Stored as 14 digits (GTIN-8/12/13 are zero-padded) so every form matches.
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE catalog.skus ADD COLUMN gtin text CHECK (gtin ~ '^[0-9]{14}$')")
    op.execute(
        "CREATE UNIQUE INDEX skus_tenant_gtin ON catalog.skus (tenant_id, gtin) WHERE gtin IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS catalog.skus_tenant_gtin")
    op.execute("ALTER TABLE catalog.skus DROP COLUMN IF EXISTS gtin")
