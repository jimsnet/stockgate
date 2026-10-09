"""supplier bills (three-way matched against purchase orders) and payments with allocations

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-09

A bill is the supplier's invoice entered against one purchase order. Matching compares each line with
the order (price, within the tenant's price tolerance) and with what was received and accepted, less what
other bills already claim: draft → matched or exception → approved (an approver overrides an exception
with a reason) → partially_paid → paid; cancelled before any payment.

Payments are money out (to suppliers, against bills) or in (from customers, against invoices). Each is
allocated to one or more documents of its party; what is not allocated stays on account.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"
_MONEY = "numeric(18, 2)"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE commerce.supplier_bills (
            tenant_id          uuid        NOT NULL,
            id                 uuid        NOT NULL,
            number             text        NOT NULL,
            status             text        NOT NULL CHECK (status IN ('draft', 'matched', 'exception',
                                   'approved', 'partially_paid', 'paid', 'cancelled')),
            purchase_order_id  uuid        NOT NULL,
            purchase_order_number text     NOT NULL,
            supplier_id        uuid        NOT NULL,
            supplier           jsonb       NOT NULL,
            facility_id        uuid        NOT NULL,
            facility           jsonb       NOT NULL,
            supplier_invoice_no text       NOT NULL,
            supplier_invoice_date date     NOT NULL,
            bill_date          date        NOT NULL,
            due_date           date        NOT NULL,
            currency           text        NOT NULL,
            exchange_rate      numeric(18, 6) NOT NULL DEFAULT 1 CHECK (exchange_rate > 0),
            place              text        CHECK (place IN ('intra', 'inter')),
            subtotal           {_MONEY}    NOT NULL DEFAULT 0,
            tax_total          {_MONEY}    NOT NULL DEFAULT 0,
            total              {_MONEY}    NOT NULL DEFAULT 0,
            taxes              jsonb       NOT NULL DEFAULT '[]',
            paid_amount        {_MONEY}    NOT NULL DEFAULT 0,
            price_tolerance_pct numeric(7, 4) NOT NULL DEFAULT 0,
            exception_count    integer     NOT NULL DEFAULT 0,
            notes              text,
            review_note        text,
            matched_by         text,
            matched_at         timestamptz,
            approved_by        text,
            approved_at        timestamptz,
            override_reason    text,
            closed_at          timestamptz,
            version            integer     NOT NULL DEFAULT 1,
            created_by         text        NOT NULL,
            updated_by         text        NOT NULL,
            created_at         timestamptz NOT NULL DEFAULT now(),
            updated_at         timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, number),
            CHECK (paid_amount >= 0 AND paid_amount <= total)
        );
        CREATE INDEX supplier_bills_status ON commerce.supplier_bills (tenant_id, status, due_date);
        CREATE INDEX supplier_bills_order ON commerce.supplier_bills (tenant_id, purchase_order_id);
        -- the same supplier invoice cannot be entered twice
        CREATE UNIQUE INDEX supplier_bills_invoice_no ON commerce.supplier_bills
            (tenant_id, supplier_id, lower(supplier_invoice_no)) WHERE status <> 'cancelled';
        """
    )
    op.execute(
        f"""
        CREATE TABLE commerce.supplier_bill_lines (
            tenant_id      uuid        NOT NULL,
            bill_id        uuid        NOT NULL,
            id             uuid        NOT NULL,
            line_no        integer     NOT NULL,
            po_line_id     uuid        NOT NULL,
            sku_id         uuid        NOT NULL,
            sku_code       text        NOT NULL,
            sku_name       text        NOT NULL,
            uom_code       text        NOT NULL,
            quantity       {_QTY}      NOT NULL CHECK (quantity > 0),
            unit_price     numeric(18, 4) NOT NULL CHECK (unit_price >= 0),
            tax_category   text,
            hsn_code       text,
            net_amount     {_MONEY}    NOT NULL,
            tax_rate       numeric(9, 4) NOT NULL DEFAULT 0,
            tax_amount     {_MONEY}    NOT NULL DEFAULT 0,
            taxes          jsonb       NOT NULL DEFAULT '[]',
            -- the three-way match of this line when the bill was last matched
            match_status   text        CHECK (match_status IN ('ok', 'exception')),
            issues         jsonb       NOT NULL DEFAULT '[]',
            ordered_qty    {_QTY},
            order_price    numeric(18, 4),
            accepted_qty   {_QTY},
            billed_elsewhere_qty {_QTY},
            PRIMARY KEY (tenant_id, bill_id, line_no),
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, bill_id) REFERENCES commerce.supplier_bills (tenant_id, id)
                ON DELETE CASCADE
        );
        CREATE INDEX supplier_bill_lines_po_line ON commerce.supplier_bill_lines (tenant_id, po_line_id);
        """
    )
    op.execute(
        f"""
        CREATE TABLE commerce.payments (
            tenant_id      uuid        NOT NULL,
            id             uuid        NOT NULL,
            number         text        NOT NULL,
            direction      text        NOT NULL CHECK (direction IN ('out', 'in')),
            status         text        NOT NULL CHECK (status IN ('posted', 'cancelled')),
            party_id       uuid        NOT NULL,
            party          jsonb       NOT NULL,
            payment_date   date        NOT NULL,
            method         text        NOT NULL CHECK (method IN ('bank_transfer', 'cheque', 'cash',
                               'upi', 'card', 'other')),
            reference      text,
            currency       text        NOT NULL,
            exchange_rate  numeric(18, 6) NOT NULL DEFAULT 1 CHECK (exchange_rate > 0),
            amount         {_MONEY}    NOT NULL CHECK (amount > 0),
            allocated      {_MONEY}    NOT NULL DEFAULT 0,
            notes          text,
            review_note    text,
            version        integer     NOT NULL DEFAULT 1,
            created_by     text        NOT NULL,
            updated_by     text        NOT NULL,
            created_at     timestamptz NOT NULL DEFAULT now(),
            updated_at     timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, number),
            CHECK (allocated >= 0 AND allocated <= amount)
        );
        CREATE INDEX payments_party ON commerce.payments (tenant_id, direction, party_id, payment_date);
        CREATE TABLE commerce.payment_allocations (
            tenant_id      uuid        NOT NULL,
            id             bigserial   NOT NULL,
            payment_id     uuid        NOT NULL,
            document_type  text        NOT NULL CHECK (document_type IN ('supplier_bill', 'sales_invoice')),
            document_id    uuid        NOT NULL,
            document_number text       NOT NULL,
            amount         {_MONEY}    NOT NULL CHECK (amount > 0),
            created_by     text        NOT NULL,
            created_at     timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, payment_id) REFERENCES commerce.payments (tenant_id, id)
                ON DELETE CASCADE
        );
        CREATE INDEX payment_allocations_payment ON commerce.payment_allocations (tenant_id, payment_id);
        CREATE INDEX payment_allocations_document
            ON commerce.payment_allocations (tenant_id, document_type, document_id);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS commerce.payment_allocations")
    op.execute("DROP TABLE IF EXISTS commerce.payments")
    op.execute("DROP TABLE IF EXISTS commerce.supplier_bill_lines")
    op.execute("DROP TABLE IF EXISTS commerce.supplier_bills")
