"""transit: stock between two positions (two-step transfers), transfer transaction kinds

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-06

A transfer ships stock out of its source position (``transfer_out``) into ``transit`` and later puts it into
the destination position (``transfer_in``). In-transit stock is on hand at neither position.
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

_KINDS = "'receipt', 'qc', 'consumption', 'adjustment', 'serialize', 'reserve', 'release'"


def upgrade() -> None:
    op.execute("ALTER TABLE inventory.transactions DROP CONSTRAINT transactions_kind_check")
    op.execute(
        "ALTER TABLE inventory.transactions ADD CONSTRAINT transactions_kind_check "
        f"CHECK (kind IN ({_KINDS}, 'transfer_out', 'transfer_in'))"
    )
    op.execute(
        """
        CREATE TABLE inventory.transit (
            tenant_id               uuid           NOT NULL,
            id                      uuid           NOT NULL,
            stock_item_id           uuid           NOT NULL,
            sku_id                  uuid           NOT NULL,
            qc_status               text           NOT NULL
                                    CHECK (qc_status IN ('pending', 'passed', 'failed')),
            quantity                numeric(18, 6) NOT NULL CHECK (quantity > 0),
            from_facility_id        uuid           NOT NULL,
            from_store_id           uuid           NOT NULL,
            to_facility_id          uuid           NOT NULL,
            to_store_id             uuid           NOT NULL,
            document_type           text           NOT NULL,
            document_id             uuid           NOT NULL,
            status                  text           NOT NULL CHECK (status IN ('in_transit', 'received')),
            shipped_transaction_id  uuid           NOT NULL,
            received_transaction_id uuid,
            shipped_at              timestamptz    NOT NULL,
            received_at             timestamptz,
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, stock_item_id) REFERENCES inventory.stock_items (tenant_id, id),
            FOREIGN KEY (tenant_id, from_facility_id) REFERENCES inventory.facilities (tenant_id, id),
            FOREIGN KEY (tenant_id, from_store_id) REFERENCES inventory.stores (tenant_id, id),
            FOREIGN KEY (tenant_id, to_facility_id) REFERENCES inventory.facilities (tenant_id, id),
            FOREIGN KEY (tenant_id, to_store_id) REFERENCES inventory.stores (tenant_id, id),
            FOREIGN KEY (tenant_id, shipped_transaction_id) REFERENCES inventory.transactions (tenant_id, id),
            FOREIGN KEY (tenant_id, received_transaction_id)
                REFERENCES inventory.transactions (tenant_id, id),
            CHECK (from_facility_id <> to_facility_id OR from_store_id <> to_store_id),
            CHECK ((status = 'received') = (received_transaction_id IS NOT NULL))
        )
        """
    )
    op.execute(
        "CREATE INDEX transit_document_idx ON inventory.transit (tenant_id, document_type, document_id)"
    )
    op.execute(
        "CREATE INDEX transit_open_idx ON inventory.transit (tenant_id, sku_id) WHERE status = 'in_transit'"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS inventory.transit")
    op.execute("ALTER TABLE inventory.transactions DROP CONSTRAINT transactions_kind_check")
    # NOT VALID: posted transfer transactions stay in the history (the ledger references them)
    op.execute(
        "ALTER TABLE inventory.transactions ADD CONSTRAINT transactions_kind_check "
        f"CHECK (kind IN ({_KINDS})) NOT VALID"
    )
