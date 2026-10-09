"""purchase orders: what we order from suppliers, approved above a threshold, received through workflow

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-09

draft → submitted → approved → sent → partially_received → received → closed (fully billed); short_closed
when the rest will not come; cancelled before anything arrived. Received, accepted and rejected quantities
per line follow workflow's receipts and QC (``workflow.po_line_progress``); billed quantities follow bills.

``document_history`` records every status change of every commerce document (who, when, why).
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"
_MONEY = "numeric(18, 2)"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE commerce.document_history (
            tenant_id     uuid        NOT NULL,
            id            bigserial   NOT NULL,
            document_type text        NOT NULL,
            document_id   uuid        NOT NULL,
            action        text        NOT NULL,
            from_status   text,
            to_status     text        NOT NULL,
            note          text,
            actor         text        NOT NULL,
            at            timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id)
        );
        CREATE INDEX document_history_document
            ON commerce.document_history (tenant_id, document_type, document_id, id);
        """
    )
    op.execute(
        f"""
        CREATE TABLE commerce.purchase_orders (
            tenant_id          uuid        NOT NULL,
            id                 uuid        NOT NULL,
            number             text        NOT NULL,
            status             text        NOT NULL CHECK (status IN ('draft', 'submitted', 'approved',
                                   'sent', 'partially_received', 'received', 'closed', 'short_closed',
                                   'cancelled')),
            supplier_id        uuid        NOT NULL,
            supplier           jsonb       NOT NULL,
            facility_id        uuid        NOT NULL,
            facility           jsonb       NOT NULL,
            currency           text        NOT NULL,
            exchange_rate      numeric(18, 6) NOT NULL DEFAULT 1 CHECK (exchange_rate > 0),
            order_date         date        NOT NULL,
            expected_date      date,
            payment_terms_days integer     NOT NULL,
            supplier_ref       text,
            notes              text,
            place              text        CHECK (place IN ('intra', 'inter')),
            subtotal           {_MONEY}    NOT NULL DEFAULT 0,
            tax_total          {_MONEY}    NOT NULL DEFAULT 0,
            total              {_MONEY}    NOT NULL DEFAULT 0,
            taxes              jsonb       NOT NULL DEFAULT '[]',
            approval_required  boolean     NOT NULL DEFAULT false,
            over_receipt_tolerance_pct numeric(7, 4) NOT NULL DEFAULT 0,
            submitted_by       text,
            submitted_at       timestamptz,
            approved_by        text,
            approved_at        timestamptz,
            sent_at            timestamptz,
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
        CREATE INDEX purchase_orders_status ON commerce.purchase_orders (tenant_id, status, created_at);
        CREATE INDEX purchase_orders_supplier ON commerce.purchase_orders (tenant_id, supplier_id);
        """
    )
    op.execute(
        f"""
        CREATE TABLE commerce.purchase_order_lines (
            tenant_id         uuid        NOT NULL,
            purchase_order_id uuid        NOT NULL,
            id                uuid        NOT NULL,
            line_no           integer     NOT NULL,
            sku_id            uuid        NOT NULL,
            sku_code          text        NOT NULL,
            sku_name          text        NOT NULL,
            uom_code          text        NOT NULL,
            description       text,
            quantity          {_QTY}      NOT NULL CHECK (quantity > 0),
            unit_price        numeric(18, 4) NOT NULL CHECK (unit_price >= 0),
            tax_category      text,
            hsn_code          text,
            net_amount        {_MONEY}    NOT NULL,
            tax_rate          numeric(9, 4) NOT NULL DEFAULT 0,
            tax_amount        {_MONEY}    NOT NULL DEFAULT 0,
            taxes             jsonb       NOT NULL DEFAULT '[]',
            expected_date     date,
            facility_id       uuid        NOT NULL,
            received_qty      {_QTY}      NOT NULL DEFAULT 0,
            accepted_qty      {_QTY}      NOT NULL DEFAULT 0,
            rejected_qty      {_QTY}      NOT NULL DEFAULT 0,
            billed_qty        {_QTY}      NOT NULL DEFAULT 0,
            PRIMARY KEY (tenant_id, purchase_order_id, line_no),
            UNIQUE (tenant_id, id),
            FOREIGN KEY (tenant_id, purchase_order_id) REFERENCES commerce.purchase_orders (tenant_id, id)
                ON DELETE CASCADE
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS commerce.purchase_order_lines")
    op.execute("DROP TABLE IF EXISTS commerce.purchase_orders")
    op.execute("DROP TABLE IF EXISTS commerce.document_history")
