"""sales invoices raised from posted dispatches

Revision ID: 0008
Revises: 0007
Create Date: 2026-10-09

An invoice bills what one or more dispatches of one customer, from one facility, sent out. Drafts have no
number; issuing gives the next number of the facility's series for the financial year (GST wants a gapless
series per registration), freezes the invoice and counts its quantities as invoiced on the dispatch and
order lines. draft → issued → partially_paid → paid; an issued invoice without payments or a registered
IRN can be cancelled.

The e-invoice columns hold what the invoice registration portal returns (IRN, acknowledgement, signed QR);
``einvoice_status`` is ``not_applicable`` for B2C invoices and ``not_configured`` until the integration is on.
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"
_MONEY = "numeric(18, 2)"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE commerce.sales_invoices (
            tenant_id          uuid        NOT NULL,
            id                 uuid        NOT NULL,
            number             text,
            status             text        NOT NULL CHECK (status IN ('draft', 'issued', 'partially_paid',
                                   'paid', 'cancelled')),
            customer_id        uuid        NOT NULL,
            customer           jsonb       NOT NULL,
            facility_id        uuid        NOT NULL,
            facility           jsonb       NOT NULL,
            orders             jsonb       NOT NULL DEFAULT '[]',
            dispatches         jsonb       NOT NULL DEFAULT '[]',
            invoice_date       date        NOT NULL,
            due_date           date        NOT NULL,
            payment_terms_days integer     NOT NULL DEFAULT 0,
            currency           text        NOT NULL,
            exchange_rate      numeric(18, 6) NOT NULL DEFAULT 1 CHECK (exchange_rate > 0),
            place              text        CHECK (place IN ('intra', 'inter')),
            supply_region      text,
            subtotal           {_MONEY}    NOT NULL DEFAULT 0,
            tax_total          {_MONEY}    NOT NULL DEFAULT 0,
            round_off          {_MONEY}    NOT NULL DEFAULT 0,
            total              {_MONEY}    NOT NULL DEFAULT 0,
            taxes              jsonb       NOT NULL DEFAULT '[]',
            paid_amount        {_MONEY}    NOT NULL DEFAULT 0,
            notes              text,
            review_note        text,
            issued_by          text,
            issued_at          timestamptz,
            cancelled_at       timestamptz,
            einvoice_status    text        NOT NULL DEFAULT 'not_applicable'
                                   CHECK (einvoice_status IN ('not_applicable', 'not_configured', 'pending',
                                   'registered', 'failed', 'cancelled')),
            irn                text,
            ack_no             text,
            ack_date           timestamptz,
            signed_qr          text,
            einvoice_error     jsonb,
            version            integer     NOT NULL DEFAULT 1,
            created_by         text        NOT NULL,
            updated_by         text        NOT NULL,
            created_at         timestamptz NOT NULL DEFAULT now(),
            updated_at         timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            CHECK (paid_amount >= 0 AND paid_amount <= total),
            CHECK (status = 'draft' OR status = 'cancelled' OR number IS NOT NULL)
        );
        CREATE UNIQUE INDEX sales_invoices_number ON commerce.sales_invoices (tenant_id, number)
            WHERE number IS NOT NULL;
        CREATE UNIQUE INDEX sales_invoices_irn ON commerce.sales_invoices (tenant_id, irn)
            WHERE irn IS NOT NULL;
        CREATE INDEX sales_invoices_customer ON commerce.sales_invoices (tenant_id, customer_id, status);
        CREATE INDEX sales_invoices_date ON commerce.sales_invoices (tenant_id, invoice_date);
        """
    )
    op.execute(
        f"""
        CREATE TABLE commerce.sales_invoice_lines (
            tenant_id      uuid        NOT NULL,
            invoice_id     uuid        NOT NULL,
            id             uuid        NOT NULL,
            line_no        integer     NOT NULL,
            dispatch_id    uuid        NOT NULL,
            dispatch_number text       NOT NULL,
            customer_order_id uuid     NOT NULL,
            customer_order_number text NOT NULL,
            order_line_id  uuid        NOT NULL,
            sku_id         uuid        NOT NULL,
            sku_code       text        NOT NULL,
            sku_name       text        NOT NULL,
            uom_code       text        NOT NULL,
            description    text,
            quantity       {_QTY}      NOT NULL CHECK (quantity > 0),
            unit_price     numeric(18, 4) NOT NULL CHECK (unit_price >= 0),
            tax_category   text,
            hsn_code       text,
            net_amount     {_MONEY}    NOT NULL,
            tax_rate       numeric(9, 4) NOT NULL DEFAULT 0,
            tax_amount     {_MONEY}    NOT NULL DEFAULT 0,
            taxes          jsonb       NOT NULL DEFAULT '[]',
            PRIMARY KEY (tenant_id, invoice_id, line_no),
            UNIQUE (tenant_id, id),
            UNIQUE (tenant_id, invoice_id, dispatch_id, order_line_id),
            FOREIGN KEY (tenant_id, invoice_id) REFERENCES commerce.sales_invoices (tenant_id, id)
                ON DELETE CASCADE,
            FOREIGN KEY (tenant_id, dispatch_id, order_line_id)
                REFERENCES commerce.dispatch_lines (tenant_id, dispatch_id, order_line_id)
        );
        CREATE INDEX sales_invoice_lines_dispatch
            ON commerce.sales_invoice_lines (tenant_id, dispatch_id, order_line_id);
        CREATE INDEX sales_invoice_lines_order ON commerce.sales_invoice_lines (tenant_id, customer_order_id);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS commerce.sales_invoice_lines")
    op.execute("DROP TABLE IF EXISTS commerce.sales_invoices")
