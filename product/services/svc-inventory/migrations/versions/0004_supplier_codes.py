"""supplier codes: which supplier a pack or lot came from, and the code printed on it

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-06

A supplier code identifies one received pack (or one delivery into a lot) at that supplier. Receiving the
same code from the same supplier again is refused unless a supervisor overrides it with a reason; an
override row does not take part in the uniqueness, so the code stays traceable to every receipt.
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE inventory.packs ADD COLUMN supplier_id uuid")
    op.execute("ALTER TABLE inventory.stock_items ADD COLUMN supplier_id uuid")
    op.execute(
        """
        CREATE TABLE inventory.supplier_codes (
            tenant_id       uuid        NOT NULL,
            id              uuid        NOT NULL,
            supplier_id     uuid        NOT NULL,
            code            text        NOT NULL CHECK (char_length(code) BETWEEN 1 AND 200),
            raw             text        CHECK (char_length(raw) <= 512),
            sku_id          uuid        NOT NULL,
            pack_id         uuid,
            stock_item_id   uuid        NOT NULL,
            transaction_id  uuid        NOT NULL,
            received_at     timestamptz NOT NULL,
            override_reason text        CHECK (char_length(override_reason) BETWEEN 1 AND 500),
            override_by     text,
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, pack_id) REFERENCES inventory.packs (tenant_id, id),
            FOREIGN KEY (tenant_id, stock_item_id) REFERENCES inventory.stock_items (tenant_id, id),
            FOREIGN KEY (tenant_id, transaction_id) REFERENCES inventory.transactions (tenant_id, id),
            CHECK ((override_reason IS NULL) = (override_by IS NULL))
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX supplier_codes_once_idx "
        "ON inventory.supplier_codes (tenant_id, supplier_id, code) WHERE override_reason IS NULL"
    )
    op.execute("CREATE INDEX supplier_codes_code_idx ON inventory.supplier_codes (tenant_id, code)")
    op.execute("CREATE INDEX supplier_codes_raw_idx ON inventory.supplier_codes (tenant_id, raw)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS inventory.supplier_codes")
    op.execute("ALTER TABLE inventory.stock_items DROP COLUMN IF EXISTS supplier_id")
    op.execute("ALTER TABLE inventory.packs DROP COLUMN IF EXISTS supplier_id")
