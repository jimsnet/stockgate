"""customer orders: stock reserved and production raised for commerce's customer orders

Revision ID: 0014
Revises: 0013
Create Date: 2026-10-09

``customer_orders`` and ``customer_order_lines`` are workflow's copy of commerce's orders
(``commerce.customer_order_changed``, ``order_status`` and ``source_version`` as commerce has them). The copy
is also a workflow document: it holds the reservations of the ``from_stock`` lines (``order_reservations``,
``status`` idle / reserving / releasing while inventory answers). ``make`` lines raise production issues,
which name the order line they are for (``issues.customer_order_line_id``); sub-assemblies raised for the
same line name it too. What is reserved and made per line goes back as ``workflow.customer_order_progress``.
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE workflow.customer_orders (
            tenant_id      uuid        NOT NULL,
            id             uuid        NOT NULL,
            number         text        NOT NULL,
            status         text        NOT NULL DEFAULT 'idle'
                               CHECK (status IN ('idle', 'reserving', 'releasing')),
            order_status   text        NOT NULL,
            customer_id    uuid        NOT NULL,
            customer_code  text        NOT NULL,
            customer_name  text        NOT NULL,
            facility_id    uuid        NOT NULL,
            source_version integer     NOT NULL,
            started_at     timestamptz,
            pending_key    text,
            last_error     jsonb,
            attempts       integer     NOT NULL DEFAULT 0,
            version        integer     NOT NULL DEFAULT 1,
            created_by     text        NOT NULL,
            updated_by     text        NOT NULL,
            created_at     timestamptz NOT NULL DEFAULT now(),
            updated_at     timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id)
        );
        CREATE INDEX customer_orders_status ON workflow.customer_orders (tenant_id, order_status);
        """
    )
    op.execute(
        f"""
        CREATE TABLE workflow.customer_order_lines (
            tenant_id         uuid    NOT NULL,
            customer_order_id uuid    NOT NULL,
            id                uuid    NOT NULL,
            line_no           integer NOT NULL,
            sku_id            uuid    NOT NULL,
            mode              text    NOT NULL CHECK (mode IN ('from_stock', 'make')),
            quantity          {_QTY}  NOT NULL,
            facility_id       uuid    NOT NULL,
            due_date          date,
            dispatched_quantity {_QTY} NOT NULL DEFAULT 0,
            problem           jsonb,
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, customer_order_id) REFERENCES workflow.customer_orders (tenant_id, id)
                ON DELETE CASCADE
        );
        CREATE INDEX customer_order_lines_order
            ON workflow.customer_order_lines (tenant_id, customer_order_id, line_no);
        """
    )
    op.execute(
        f"""
        CREATE TABLE workflow.order_reservations (
            tenant_id         uuid   NOT NULL,
            id                uuid   NOT NULL,   -- inventory's reservation id
            customer_order_id uuid   NOT NULL,
            stock_item_id     uuid   NOT NULL,
            code              text   NOT NULL,
            sku_id            uuid   NOT NULL,
            facility_id       uuid   NOT NULL,
            store_id          uuid   NOT NULL,
            quantity          {_QTY} NOT NULL,
            open_quantity     {_QTY} NOT NULL,
            picked_quantity   {_QTY} NOT NULL DEFAULT 0,
            status            text   NOT NULL,
            expiry_date       date,
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, customer_order_id) REFERENCES workflow.customer_orders (tenant_id, id)
        );
        CREATE INDEX order_reservations_order
            ON workflow.order_reservations (tenant_id, customer_order_id, sku_id);
        ALTER TABLE workflow.issues ADD COLUMN customer_order_id uuid;
        ALTER TABLE workflow.issues ADD COLUMN customer_order_line_id uuid;
        CREATE INDEX issues_customer_order ON workflow.issues (tenant_id, customer_order_id)
            WHERE customer_order_id IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS workflow.issues_customer_order;
        ALTER TABLE workflow.issues DROP COLUMN IF EXISTS customer_order_line_id;
        ALTER TABLE workflow.issues DROP COLUMN IF EXISTS customer_order_id;
        DROP TABLE IF EXISTS workflow.order_reservations;
        DROP TABLE IF EXISTS workflow.customer_order_lines;
        DROP TABLE IF EXISTS workflow.customer_orders;
        """
    )
