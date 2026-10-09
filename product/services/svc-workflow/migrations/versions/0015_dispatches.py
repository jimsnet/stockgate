"""dispatches: goods leaving to a customer against a customer order (delivery notes, DN-)

Revision ID: 0015
Revises: 0014
Create Date: 2026-10-09

A dispatch takes chosen quantities of a customer order's lines. Its stock is allotted first from what the
order already holds (``source = 'order'``: the order's reservations) and the rest is reserved for the
dispatch itself (``source = 'dispatch'``). Operators pick by scan; posting sends one ``dispatch``
transaction to inventory. ``dispatch_items`` keeps what actually left (batches and serial numbers) for the
delivery note and the invoice.
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE workflow.dispatches (
            tenant_id             uuid        NOT NULL,
            id                    uuid        NOT NULL,
            number                text        NOT NULL,
            status                text        NOT NULL CHECK (status IN ('draft', 'reserving', 'ready',
                                      'dispatching', 'dispatched', 'releasing', 'cancelled')),
            customer_order_id     uuid        NOT NULL,
            customer_order_number text        NOT NULL,
            customer_id           uuid        NOT NULL,
            customer_code         text        NOT NULL,
            customer_name         text        NOT NULL,
            facility_id           uuid        NOT NULL,
            transport             jsonb,
            notes                 text,
            dispatched_at         timestamptz,
            cancelled_at          timestamptz,
            pending_key           text,
            last_error            jsonb,
            attempts              integer     NOT NULL DEFAULT 0,
            version               integer     NOT NULL DEFAULT 1,
            created_by            text        NOT NULL,
            updated_by            text        NOT NULL,
            created_at            timestamptz NOT NULL DEFAULT now(),
            updated_at            timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, number),
            FOREIGN KEY (tenant_id, customer_order_id) REFERENCES workflow.customer_orders (tenant_id, id)
        );
        CREATE INDEX dispatches_order ON workflow.dispatches (tenant_id, customer_order_id);
        CREATE INDEX dispatches_status ON workflow.dispatches (tenant_id, status, created_at DESC);
        """
    )
    op.execute(
        f"""
        CREATE TABLE workflow.dispatch_lines (
            tenant_id           uuid    NOT NULL,
            dispatch_id         uuid    NOT NULL,
            id                  uuid    NOT NULL,
            line_no             integer NOT NULL,
            order_line_id       uuid    NOT NULL,
            sku_id              uuid    NOT NULL,
            quantity            {_QTY}  NOT NULL CHECK (quantity > 0),
            dispatched_quantity {_QTY}  NOT NULL DEFAULT 0,
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, dispatch_id, order_line_id),
            FOREIGN KEY (tenant_id, dispatch_id) REFERENCES workflow.dispatches (tenant_id, id)
                ON DELETE CASCADE
        );
        CREATE TABLE workflow.dispatch_allocations (
            tenant_id       uuid   NOT NULL,
            dispatch_id     uuid   NOT NULL,
            reservation_id  uuid   NOT NULL,   -- inventory's reservation (the order's or the dispatch's)
            source          text   NOT NULL CHECK (source IN ('order', 'dispatch')),
            stock_item_id   uuid   NOT NULL,
            code            text   NOT NULL,
            sku_id          uuid   NOT NULL,
            facility_id     uuid   NOT NULL,
            store_id        uuid   NOT NULL,
            quantity        {_QTY} NOT NULL CHECK (quantity > 0),
            picked_quantity {_QTY} NOT NULL DEFAULT 0,
            status          text   NOT NULL CHECK (status IN ('active', 'released', 'consumed')),
            expiry_date     date,
            PRIMARY KEY (tenant_id, dispatch_id, reservation_id),
            FOREIGN KEY (tenant_id, dispatch_id) REFERENCES workflow.dispatches (tenant_id, id)
        );
        CREATE INDEX dispatch_allocations_reservation
            ON workflow.dispatch_allocations (tenant_id, reservation_id) WHERE status = 'active';
        CREATE TABLE workflow.dispatch_items (
            tenant_id     uuid   NOT NULL,
            dispatch_id   uuid   NOT NULL,
            stock_item_id uuid   NOT NULL,
            code          text   NOT NULL,
            item_kind     text   NOT NULL,
            sku_id        uuid   NOT NULL,
            quantity      {_QTY} NOT NULL,
            expiry_date   date,
            PRIMARY KEY (tenant_id, dispatch_id, stock_item_id),
            FOREIGN KEY (tenant_id, dispatch_id) REFERENCES workflow.dispatches (tenant_id, id)
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS workflow.dispatch_items;
        DROP TABLE IF EXISTS workflow.dispatch_allocations;
        DROP TABLE IF EXISTS workflow.dispatch_lines;
        DROP TABLE IF EXISTS workflow.dispatches;
        """
    )
