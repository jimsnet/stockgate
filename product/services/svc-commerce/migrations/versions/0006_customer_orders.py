"""customer orders: what customers order from us, from stock or made to order

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-09

draft → (submitted, when approval or the credit limit asks for it) → confirmed → in_progress → ready →
partially_dispatched → dispatched → invoiced → closed; cancelled before anything was dispatched.

Each line is fulfilled ``from_stock`` (workflow reserves it) or by a production issue workflow raises from
the SKU's recipe (``make``). Workflow reports reserved and made quantities and the issues raised per line
(``workflow.customer_order_progress``); dispatches and invoices count dispatched and invoiced quantities.
``credit`` keeps the credit check made at confirmation (limit, exposure before the order, the order).
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"
_MONEY = "numeric(18, 2)"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE commerce.customer_orders (
            tenant_id          uuid        NOT NULL,
            id                 uuid        NOT NULL,
            number             text        NOT NULL,
            status             text        NOT NULL CHECK (status IN ('draft', 'submitted', 'confirmed',
                                   'in_progress', 'ready', 'partially_dispatched', 'dispatched',
                                   'invoiced', 'closed', 'cancelled')),
            customer_id        uuid        NOT NULL,
            customer           jsonb       NOT NULL,
            facility_id        uuid        NOT NULL,
            facility           jsonb       NOT NULL,
            currency           text        NOT NULL,
            exchange_rate      numeric(18, 6) NOT NULL DEFAULT 1 CHECK (exchange_rate > 0),
            order_date         date        NOT NULL,
            due_date           date,
            payment_terms_days integer     NOT NULL,
            customer_ref       text,
            notes              text,
            place              text        CHECK (place IN ('intra', 'inter')),
            subtotal           {_MONEY}    NOT NULL DEFAULT 0,
            tax_total          {_MONEY}    NOT NULL DEFAULT 0,
            total              {_MONEY}    NOT NULL DEFAULT 0,
            taxes              jsonb       NOT NULL DEFAULT '[]',
            approval_reasons   jsonb       NOT NULL DEFAULT '[]',
            credit             jsonb,
            workflow_error     jsonb,
            submitted_by       text,
            submitted_at       timestamptz,
            approved_by        text,
            approved_at        timestamptz,
            confirmed_at       timestamptz,
            started_at         timestamptz,
            closed_at          timestamptz,
            review_note        text,
            version            integer     NOT NULL DEFAULT 1,
            created_by         text        NOT NULL,
            updated_by         text        NOT NULL,
            created_at         timestamptz NOT NULL DEFAULT now(),
            updated_at         timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, number)
        );
        CREATE INDEX customer_orders_status ON commerce.customer_orders (tenant_id, status, created_at);
        CREATE INDEX customer_orders_customer ON commerce.customer_orders (tenant_id, customer_id);
        """
    )
    op.execute(
        f"""
        CREATE TABLE commerce.customer_order_lines (
            tenant_id         uuid        NOT NULL,
            customer_order_id uuid        NOT NULL,
            id                uuid        NOT NULL,
            line_no           integer     NOT NULL,
            sku_id            uuid        NOT NULL,
            sku_code          text        NOT NULL,
            sku_name          text        NOT NULL,
            uom_code          text        NOT NULL,
            description       text,
            mode              text        NOT NULL CHECK (mode IN ('from_stock', 'make')),
            quantity          {_QTY}      NOT NULL CHECK (quantity > 0),
            unit_price        numeric(18, 4) NOT NULL CHECK (unit_price >= 0),
            tax_category      text,
            hsn_code          text,
            net_amount        {_MONEY}    NOT NULL,
            tax_rate          numeric(9, 4) NOT NULL DEFAULT 0,
            tax_amount        {_MONEY}    NOT NULL DEFAULT 0,
            taxes             jsonb       NOT NULL DEFAULT '[]',
            due_date          date,
            facility_id       uuid        NOT NULL,
            reserved_qty      {_QTY}      NOT NULL DEFAULT 0,
            made_qty          {_QTY}      NOT NULL DEFAULT 0,
            dispatched_qty    {_QTY}      NOT NULL DEFAULT 0,
            invoiced_qty      {_QTY}      NOT NULL DEFAULT 0,
            production        jsonb       NOT NULL DEFAULT '[]',
            problem           jsonb,
            PRIMARY KEY (tenant_id, customer_order_id, line_no),
            UNIQUE (tenant_id, id),
            UNIQUE (tenant_id, customer_order_id, sku_id),
            FOREIGN KEY (tenant_id, customer_order_id) REFERENCES commerce.customer_orders (tenant_id, id)
                ON DELETE CASCADE
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS commerce.customer_order_lines")
    op.execute("DROP TABLE IF EXISTS commerce.customer_orders")
