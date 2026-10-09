"""dispatches: commerce's copy of posted dispatches (what left, per order line), to invoice from

Revision ID: 0007
Revises: 0006
Create Date: 2026-10-09

Workflow posts a dispatch (``workflow.dispatch_posted``); commerce keeps it with its lines so a sales invoice
can be raised from one or more dispatches of one customer. ``invoiced_qty`` grows as invoices are issued.
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE commerce.dispatches (
            tenant_id         uuid        NOT NULL,
            id                uuid        NOT NULL,   -- workflow's dispatch id
            number            text        NOT NULL,
            customer_order_id uuid        NOT NULL,
            customer_id       uuid        NOT NULL,
            facility_id       uuid        NOT NULL,
            dispatched_at     timestamptz NOT NULL,
            transport         jsonb,
            items             jsonb       NOT NULL DEFAULT '[]',
            invoice_status    text        NOT NULL DEFAULT 'open'
                                  CHECK (invoice_status IN ('open', 'partially_invoiced', 'invoiced')),
            created_at        timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, customer_order_id) REFERENCES commerce.customer_orders (tenant_id, id)
        );
        CREATE INDEX dispatches_customer ON commerce.dispatches (tenant_id, customer_id, invoice_status);
        CREATE INDEX dispatches_order ON commerce.dispatches (tenant_id, customer_order_id);
        """
    )
    op.execute(
        f"""
        CREATE TABLE commerce.dispatch_lines (
            tenant_id     uuid   NOT NULL,
            dispatch_id   uuid   NOT NULL,
            order_line_id uuid   NOT NULL,
            sku_id        uuid   NOT NULL,
            quantity      {_QTY} NOT NULL CHECK (quantity >= 0),
            invoiced_qty  {_QTY} NOT NULL DEFAULT 0,
            PRIMARY KEY (tenant_id, dispatch_id, order_line_id),
            FOREIGN KEY (tenant_id, dispatch_id) REFERENCES commerce.dispatches (tenant_id, id)
        );
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS commerce.dispatch_lines; DROP TABLE IF EXISTS commerce.dispatches;")
