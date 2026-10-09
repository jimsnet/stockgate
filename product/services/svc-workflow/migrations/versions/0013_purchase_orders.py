"""purchase orders: receipts against commerce's purchase order lines

Revision ID: 0013
Revises: 0012
Create Date: 2026-10-09

``purchase_orders`` and ``purchase_order_lines`` are workflow's copy of commerce's orders
(``commerce.purchase_order_changed``): what may be received against which line, and how far beyond the
ordered quantity (``over_receipt_tolerance_pct``). A receipt names the order; each of its lines may name an
order line. ``accepted_quantity`` and ``rejected_quantity`` of a receipt line are known once the stock
needs no QC (all accepted) or its inspection is completed; they are reported back to commerce as
``workflow.po_line_progress``.
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE workflow.purchase_orders (
            tenant_id   uuid        NOT NULL,
            id          uuid        NOT NULL,
            number      text        NOT NULL,
            status      text        NOT NULL,
            supplier_id uuid        NOT NULL,
            facility_id uuid        NOT NULL,
            over_receipt_tolerance_pct numeric(7, 4) NOT NULL DEFAULT 0,
            version     integer     NOT NULL,
            updated_at  timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id)
        );
        CREATE INDEX purchase_orders_supplier ON workflow.purchase_orders (tenant_id, supplier_id, status);
        """
    )
    op.execute(
        f"""
        CREATE TABLE workflow.purchase_order_lines (
            tenant_id         uuid    NOT NULL,
            purchase_order_id uuid    NOT NULL,
            id                uuid    NOT NULL,
            line_no           integer NOT NULL,
            sku_id            uuid    NOT NULL,
            quantity          {_QTY}  NOT NULL,
            facility_id       uuid    NOT NULL,
            expected_date     date,
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, purchase_order_id) REFERENCES workflow.purchase_orders (tenant_id, id)
                ON DELETE CASCADE
        );
        CREATE INDEX purchase_order_lines_order
            ON workflow.purchase_order_lines (tenant_id, purchase_order_id, line_no);
        ALTER TABLE workflow.receipts ADD COLUMN purchase_order_id uuid;
        CREATE INDEX receipts_purchase_order ON workflow.receipts (tenant_id, purchase_order_id)
            WHERE purchase_order_id IS NOT NULL;
        ALTER TABLE workflow.receipt_lines ADD COLUMN po_line_id uuid;
        ALTER TABLE workflow.receipt_lines ADD COLUMN accepted_quantity {_QTY};
        ALTER TABLE workflow.receipt_lines ADD COLUMN rejected_quantity {_QTY};
        CREATE INDEX receipt_lines_po_line ON workflow.receipt_lines (tenant_id, po_line_id)
            WHERE po_line_id IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE workflow.receipt_lines DROP COLUMN IF EXISTS rejected_quantity;
        ALTER TABLE workflow.receipt_lines DROP COLUMN IF EXISTS accepted_quantity;
        ALTER TABLE workflow.receipt_lines DROP COLUMN IF EXISTS po_line_id;
        ALTER TABLE workflow.receipts DROP COLUMN IF EXISTS purchase_order_id;
        DROP TABLE IF EXISTS workflow.purchase_order_lines;
        DROP TABLE IF EXISTS workflow.purchase_orders;
        """
    )
