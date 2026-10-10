"""tenant switches for workflow e-mails (approvals, QC waiting, outcomes, QC failures), all on by default

Revision ID: 0016
Revises: 0015
Create Date: 2026-10-10
"""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

_COLUMNS = ("email_approvals", "email_qc", "email_outcomes", "email_qc_failures")


def upgrade() -> None:
    for column in _COLUMNS:
        op.execute(f"ALTER TABLE workflow.settings ADD COLUMN {column} boolean NOT NULL DEFAULT true")


def downgrade() -> None:
    for column in _COLUMNS:
        op.execute(f"ALTER TABLE workflow.settings DROP COLUMN IF EXISTS {column}")
