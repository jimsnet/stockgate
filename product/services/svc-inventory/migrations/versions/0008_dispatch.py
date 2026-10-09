"""dispatch: QC-passed stock leaving to a customer, and which customer and order it went to

Revision ID: 0008
Revises: 0007
Create Date: 2026-10-09

``dispatch_lines`` keeps, per stock item shipped, the customer and the customer order, so a batch can be
traced forward to the customers who received it (and a recall reaches them).
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

_KINDS = (
    "'receipt', 'qc', 'consumption', 'adjustment', 'serialize', 'reserve', 'release', "
    "'transfer_out', 'transfer_in'"
)


def upgrade() -> None:
    op.execute("ALTER TABLE inventory.transactions DROP CONSTRAINT transactions_kind_check")
    op.execute(
        "ALTER TABLE inventory.transactions ADD CONSTRAINT transactions_kind_check "
        f"CHECK (kind IN ({_KINDS}, 'dispatch'))"
    )
    op.execute(
        """
        CREATE TABLE inventory.dispatch_lines (
            tenant_id             uuid           NOT NULL,
            id                    uuid           NOT NULL,
            transaction_id        uuid           NOT NULL,
            stock_item_id         uuid           NOT NULL,
            sku_id                uuid           NOT NULL,
            facility_id           uuid           NOT NULL,
            store_id              uuid           NOT NULL,
            quantity              numeric(18, 6) NOT NULL CHECK (quantity > 0),
            customer_id           uuid           NOT NULL,
            customer_code         text           NOT NULL,
            customer_name         text           NOT NULL,
            customer_order_id     uuid,
            customer_order_number text,
            document_type         text           NOT NULL,
            document_id           uuid           NOT NULL,
            document_number       text,
            dispatched_at         timestamptz    NOT NULL,
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, transaction_id) REFERENCES inventory.transactions (tenant_id, id),
            FOREIGN KEY (tenant_id, stock_item_id) REFERENCES inventory.stock_items (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX dispatch_lines_item_idx ON inventory.dispatch_lines (tenant_id, stock_item_id)")
    op.execute(
        "CREATE INDEX dispatch_lines_customer_idx ON inventory.dispatch_lines "
        "(tenant_id, customer_id, dispatched_at DESC)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS inventory.dispatch_lines")
    op.execute("ALTER TABLE inventory.transactions DROP CONSTRAINT transactions_kind_check")
    # NOT VALID: posted dispatches stay in the history (the ledger references them)
    op.execute(
        "ALTER TABLE inventory.transactions ADD CONSTRAINT transactions_kind_check "
        f"CHECK (kind IN ({_KINDS})) NOT VALID"
    )
