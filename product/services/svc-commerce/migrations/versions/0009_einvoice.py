"""einvoice: GST e-invoice and e-way bill integration (built, switched off until configured)

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-09

``einvoice_settings`` holds one row per tenant and GSTIN (a facility's registration): which provider (the NIC
IRP directly or a GSP), sandbox or production, whether it is on, and the e-way bill value threshold. Portal
credentials never live here: they are read from OpenBao (``secret/wms/<env>/einvoice/<tenant>``).

``einvoice_deliveries`` records every call to the portal (IRN, e-way bill, connection test): sent or failed,
plus the dead-lettered ones, so administrators can see what happened. Dispatches gain their e-way bill state.
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE commerce.einvoice_settings (
            tenant_id      uuid          NOT NULL,
            gstin          text          NOT NULL CHECK (gstin ~ '^[0-9]{2}[A-Z0-9]{13}$'),
            provider       text          NOT NULL DEFAULT 'nic_irp' CHECK (provider IN ('nic_irp', 'gsp')),
            gsp_name       text,
            mode           text          NOT NULL DEFAULT 'sandbox' CHECK (mode IN ('sandbox', 'production')),
            enabled        boolean       NOT NULL DEFAULT false,
            eway_enabled   boolean       NOT NULL DEFAULT false,
            eway_threshold numeric(18, 2) NOT NULL DEFAULT 50000 CHECK (eway_threshold >= 0),
            api_base_url   text,
            version        integer       NOT NULL DEFAULT 1,
            created_by     text          NOT NULL,
            created_at     timestamptz   NOT NULL DEFAULT now(),
            updated_by     text          NOT NULL,
            updated_at     timestamptz   NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, gstin)
        );
        """
    )
    op.execute(
        """
        CREATE TABLE commerce.einvoice_deliveries (
            tenant_id       uuid        NOT NULL,
            id              uuid        NOT NULL,
            kind            text        NOT NULL CHECK (kind IN ('irn', 'eway', 'test')),
            document_type   text,
            document_id     uuid,
            document_number text,
            gstin           text        NOT NULL,
            provider        text        NOT NULL,
            mode            text        NOT NULL,
            status          text        NOT NULL CHECK (status IN ('sent', 'failed', 'dead_letter')),
            event_id        uuid,
            result          jsonb,
            error           jsonb,
            duration_ms     integer,
            created_by      text        NOT NULL,
            created_at      timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id)
        );
        CREATE INDEX einvoice_deliveries_recent ON commerce.einvoice_deliveries (tenant_id, created_at DESC);
        CREATE INDEX einvoice_deliveries_document ON commerce.einvoice_deliveries (tenant_id, document_id);
        """
    )
    op.execute(
        """
        ALTER TABLE commerce.dispatches
            ADD COLUMN value            numeric(18, 2),
            ADD COLUMN eway_status      text NOT NULL DEFAULT 'not_applicable' CHECK (eway_status IN (
                'not_applicable', 'not_configured', 'pending', 'generated', 'failed')),
            ADD COLUMN eway_bill_no     text,
            ADD COLUMN eway_bill_date   timestamptz,
            ADD COLUMN eway_valid_until timestamptz,
            ADD COLUMN eway_error       jsonb;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE commerce.dispatches DROP COLUMN value, DROP COLUMN eway_status, DROP COLUMN eway_bill_no,
            DROP COLUMN eway_bill_date, DROP COLUMN eway_valid_until, DROP COLUMN eway_error;
        DROP TABLE IF EXISTS commerce.einvoice_deliveries;
        DROP TABLE IF EXISTS commerce.einvoice_settings;
        """
    )
