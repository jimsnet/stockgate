"""corrections: stock corrections (counted quantity differs, damage, loss, stock found)

Revision ID: 0012
Revises: 0011
Create Date: 2026-10-09

A correction lists stock positions (stock item, facility, store, QC status) with the quantity the counter
saw on the system and the quantity they counted. draft → submitted → (approved) posting → posted; an
approver may reject it instead. Inventory posts one adjustment and refuses a line whose stock changed after
it was counted.
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE workflow.corrections (
            tenant_id   uuid        NOT NULL,
            id          uuid        NOT NULL,
            number      text        NOT NULL,
            pending_key text,
            last_error  jsonb,
            attempts    integer     NOT NULL DEFAULT 0,
            version     integer     NOT NULL DEFAULT 1,
            created_by  text        NOT NULL,
            updated_by  text        NOT NULL,
            created_at  timestamptz NOT NULL DEFAULT now(),
            updated_at  timestamptz NOT NULL DEFAULT now(),
            status      text        NOT NULL CHECK (status IN ('draft', 'submitted', 'posting', 'posted',
                                        'rejected', 'cancelled')),
            facility_id uuid        NOT NULL,
            reason_code text        NOT NULL,
            notes       text,
            submitted_at timestamptz,
            approved_by text,
            approved_at timestamptz,
            rejected_by text,
            rejected_at timestamptz,
            review_note text,
            posted_at   timestamptz,
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, number)
        )
        """
    )
    op.execute(
        f"""
        CREATE TABLE workflow.correction_lines (
            tenant_id     uuid    NOT NULL,
            correction_id uuid    NOT NULL,
            line_no       integer NOT NULL,
            stock_item_id uuid    NOT NULL,
            code          text    NOT NULL,
            sku_id        uuid    NOT NULL,
            facility_id   uuid    NOT NULL,
            store_id      uuid    NOT NULL,
            qc_status     text    NOT NULL CHECK (qc_status IN ('pending', 'passed', 'failed')),
            expected      {_QTY}  NOT NULL CHECK (expected >= 0),
            counted       {_QTY}  NOT NULL CHECK (counted >= 0),
            PRIMARY KEY (tenant_id, correction_id, line_no),
            UNIQUE (tenant_id, correction_id, stock_item_id, facility_id, store_id, qc_status),
            FOREIGN KEY (tenant_id, correction_id) REFERENCES workflow.corrections (tenant_id, id)
                ON DELETE CASCADE
        )
        """
    )
    op.execute("CREATE INDEX corrections_status ON workflow.corrections (tenant_id, status, created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS workflow.correction_lines")
    op.execute("DROP TABLE IF EXISTS workflow.corrections")
