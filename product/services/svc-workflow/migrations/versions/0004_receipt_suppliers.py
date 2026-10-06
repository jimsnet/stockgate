"""receipt suppliers: every receipt names its supplier; lines carry the supplier's code and any override

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-06

``receipts.supplier_id`` is required by the API; the column stays nullable for receipts written before.
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE workflow.suppliers (
            tenant_id uuid NOT NULL, id uuid NOT NULL, code text NOT NULL, name text NOT NULL,
            status text NOT NULL, version integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute("ALTER TABLE workflow.receipts ADD COLUMN supplier_id uuid")
    op.execute("CREATE INDEX receipts_supplier_idx ON workflow.receipts (tenant_id, supplier_id)")
    op.execute(
        """
        ALTER TABLE workflow.receipt_lines
            ADD COLUMN supplier_code   text CHECK (char_length(supplier_code) BETWEEN 1 AND 200),
            ADD COLUMN supplier_raw    text CHECK (char_length(supplier_raw) <= 512),
            ADD COLUMN override_reason text CHECK (char_length(override_reason) BETWEEN 1 AND 500),
            ADD COLUMN override_by     text,
            ADD CONSTRAINT receipt_lines_override_check
                CHECK ((override_reason IS NULL) = (override_by IS NULL))
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE workflow.receipt_lines
            DROP CONSTRAINT IF EXISTS receipt_lines_override_check,
            DROP COLUMN IF EXISTS supplier_code,
            DROP COLUMN IF EXISTS supplier_raw,
            DROP COLUMN IF EXISTS override_reason,
            DROP COLUMN IF EXISTS override_by
        """
    )
    op.execute("ALTER TABLE workflow.receipts DROP COLUMN IF EXISTS supplier_id")
    op.execute("DROP TABLE IF EXISTS workflow.suppliers")
