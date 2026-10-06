"""issue consumptions: what each issue actually took, per stock item (lot, unit or pack code)

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-06

Filled from ``inventory.stock_consumed``; issues fulfilled before this revision have no rows.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE workflow.issue_consumptions (
            tenant_id      uuid           NOT NULL,
            issue_id       uuid           NOT NULL,
            stock_item_id  uuid           NOT NULL,
            code           text           NOT NULL,
            item_kind      text           NOT NULL,
            sku_id         uuid           NOT NULL,
            facility_id    uuid           NOT NULL,
            store_id       uuid           NOT NULL,
            quantity       numeric(18, 6) NOT NULL CHECK (quantity > 0),
            last_issued_at timestamptz    NOT NULL,
            PRIMARY KEY (tenant_id, issue_id, stock_item_id),
            FOREIGN KEY (tenant_id, issue_id) REFERENCES workflow.issues (tenant_id, id)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS workflow.issue_consumptions")
