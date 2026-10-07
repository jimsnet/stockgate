"""document numbers on transactions

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-07

The number of the document a transaction belongs to (RC-000001, QC-000002, IS-000003 ...), as the workflow
service sends it, so stock and its history can name the receipt, inspection or issue without asking
workflow. Transactions posted before this revision have none.
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE inventory.transactions ADD COLUMN document_number text")


def downgrade() -> None:
    op.execute("ALTER TABLE inventory.transactions DROP COLUMN IF EXISTS document_number")
