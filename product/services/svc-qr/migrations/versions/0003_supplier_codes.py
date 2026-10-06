"""supplier codes: the supplier's own label on a pack or lot delivery resolves to our stock code

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-06

Fed by inventory's receipts. A code may have been received more than once (a supervisor allowed a repeat),
so a scan can match several targets; resolve then lists them instead of guessing.
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE qr.supplier_codes (
            tenant_id   uuid        NOT NULL,
            id          uuid        NOT NULL,
            supplier_id uuid        NOT NULL,
            code        text        NOT NULL,
            raw         text,
            target_id   uuid        NOT NULL,
            received_at timestamptz NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX supplier_codes_code_idx ON qr.supplier_codes (tenant_id, code)")
    op.execute("CREATE INDEX supplier_codes_raw_idx ON qr.supplier_codes (tenant_id, raw)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS qr.supplier_codes")
