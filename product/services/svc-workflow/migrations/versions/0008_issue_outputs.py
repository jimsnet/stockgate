"""issue outputs: the product batches a production issue made

Revision ID: 0008
Revises: 0007
Create Date: 2026-10-07

An issue raised for a product (from its recipe) records what it made once its materials are issued. The
output is received into stock against the issue, so inventory can trace each product batch back to the
material batches the issue consumed, and those to their receipts.
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE workflow.issue_outputs (
            tenant_id     uuid           NOT NULL,
            issue_id      uuid           NOT NULL,
            stock_item_id uuid           NOT NULL,
            code          text           NOT NULL,
            item_kind     text           NOT NULL,
            sku_id        uuid           NOT NULL,
            facility_id   uuid           NOT NULL,
            store_id      uuid           NOT NULL,
            qc_status     text           NOT NULL,
            quantity      numeric(18, 6) NOT NULL CHECK (quantity > 0),
            expiry_date   date,
            recorded_at   timestamptz    NOT NULL,
            recorded_by   text           NOT NULL,
            PRIMARY KEY (tenant_id, issue_id, stock_item_id, facility_id, store_id),
            FOREIGN KEY (tenant_id, issue_id) REFERENCES workflow.issues (tenant_id, id)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS workflow.issue_outputs")
