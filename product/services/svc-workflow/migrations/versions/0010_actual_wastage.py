"""actual wastage: what was really wasted of the material an issue consumed

Revision ID: 0010
Revises: 0009
Create Date: 2026-10-08

A recipe's wastage is what is expected; once materials are issued, the operator records how much of each
line was really wasted. The line keeps the latest figure (NULL = not recorded yet); every recording is
also kept, oldest first, so a correction does not hide the earlier figure.
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"


def upgrade() -> None:
    op.execute(
        f"ALTER TABLE workflow.issue_lines "
        f"ADD COLUMN wasted_quantity {_QTY} CHECK (wasted_quantity >= 0), "
        "ADD COLUMN wastage_notes text, "
        "ADD COLUMN wastage_recorded_by text, "
        "ADD COLUMN wastage_recorded_at timestamptz"
    )
    op.execute(
        f"""
        CREATE TABLE workflow.issue_wastage_records (
            tenant_id       uuid        NOT NULL,
            id              bigserial,
            issue_id        uuid        NOT NULL,
            line_no         integer     NOT NULL,
            wasted_quantity {_QTY}      NOT NULL CHECK (wasted_quantity >= 0),
            notes           text,
            recorded_by     text        NOT NULL,
            recorded_at     timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute(
        "CREATE INDEX issue_wastage_records_issue ON workflow.issue_wastage_records (tenant_id, issue_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS workflow.issue_wastage_records")
    op.execute(
        "ALTER TABLE workflow.issue_lines DROP COLUMN IF EXISTS wasted_quantity, "
        "DROP COLUMN IF EXISTS wastage_notes, DROP COLUMN IF EXISTS wastage_recorded_by, "
        "DROP COLUMN IF EXISTS wastage_recorded_at"
    )
