"""manufacture date on receipt lines

Revision ID: 0007
Revises: 0006
Create Date: 2026-10-07

When the supplier made the goods; inventory keeps it on the stock items the line creates.
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE workflow.receipt_lines ADD COLUMN manufacture_date date, "
        "ADD CONSTRAINT receipt_lines_made_before_expiry "
        "CHECK (manufacture_date IS NULL OR expiry_date IS NULL OR manufacture_date <= expiry_date)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE workflow.receipt_lines DROP COLUMN IF EXISTS manufacture_date")
