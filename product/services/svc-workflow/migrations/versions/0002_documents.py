"""documents: catalog copy, inbound receipts, QC inspections, stock issues, transfer routes and transfers

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-06

Workflow documents authorize stock changes; inventory posts them. Workflow never writes stock: it asks
inventory with a ``workflow.posting_requested`` event and follows the answer (``pending_key`` is the
idempotency key of the request a document is waiting for). See ``wms_workflow.documents``.
"""

from alembic import op
from wms_common.consumer import create_inbox_table, drop_inbox_table

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"

# Columns every document header shares.
_DOCUMENT = """
    tenant_id   uuid        NOT NULL,
    id          uuid        NOT NULL,
    number      text        NOT NULL,
    pending_key text,
    last_error  jsonb,
    attempts    integer     NOT NULL DEFAULT 0,
    version     integer     NOT NULL DEFAULT 1,
    created_by  text        NOT NULL,
    updated_by  text        NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
"""


def upgrade() -> None:
    create_inbox_table(op, "workflow")
    op.execute(
        """
        CREATE TABLE workflow.code_counters (
            tenant_id uuid   NOT NULL,
            name      text   NOT NULL,
            value     bigint NOT NULL,
            PRIMARY KEY (tenant_id, name)
        )
        """
    )

    # --- local copy of catalog master data (upserted by version from catalog events) -----------------
    op.execute(
        """
        CREATE TABLE workflow.uoms (
            tenant_id uuid NOT NULL, id uuid NOT NULL, code text NOT NULL, decimal_places smallint NOT NULL,
            status text NOT NULL, version integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE workflow.skus (
            tenant_id uuid NOT NULL, id uuid NOT NULL, sku_code text NOT NULL, name text NOT NULL,
            tracking_mode text NOT NULL, serialize_on text, base_uom_code text NOT NULL,
            requires_qc boolean NOT NULL, re_qc_on_transfer boolean NOT NULL, status text NOT NULL,
            version integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE workflow.facilities (
            tenant_id uuid NOT NULL, id uuid NOT NULL, code text NOT NULL, name text NOT NULL,
            path text NOT NULL COLLATE "C", status text NOT NULL, version integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE workflow.stores (
            tenant_id uuid NOT NULL, id uuid NOT NULL, code text NOT NULL, name text NOT NULL,
            kind_code text NOT NULL, allocatable boolean NOT NULL, is_default boolean NOT NULL,
            status text NOT NULL, version integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )

    # --- inbound receipts (P2-F01) --------------------------------------------------------------------
    op.execute(
        f"""
        CREATE TABLE workflow.receipts (
            {_DOCUMENT}
            status         text NOT NULL CHECK (status IN ('draft', 'posting', 'posted', 'cancelled')),
            facility_id    uuid NOT NULL,
            store_id       uuid,
            source_ref     text,
            notes          text,
            transaction_id uuid,
            result         jsonb,
            posted_at      timestamptz,
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, number)
        )
        """
    )
    op.execute(
        f"""
        CREATE TABLE workflow.receipt_lines (
            tenant_id   uuid    NOT NULL,
            receipt_id  uuid    NOT NULL,
            line_no     integer NOT NULL,
            sku_id      uuid    NOT NULL,
            quantity    {_QTY}  NOT NULL CHECK (quantity > 0),
            lot_code    text,
            expiry_date date,
            block_size  integer,
            groups      jsonb,
            unit_expiry jsonb,
            PRIMARY KEY (tenant_id, receipt_id, line_no),
            FOREIGN KEY (tenant_id, receipt_id) REFERENCES workflow.receipts (tenant_id, id) ON DELETE CASCADE
        )
        """
    )

    # --- quality inspections (P2-F02) ---------------------------------------------------------------
    op.execute(
        f"""
        CREATE TABLE workflow.inspections (
            {_DOCUMENT}
            status        text NOT NULL CHECK (status IN ('open', 'posting', 'completed', 'cancelled')),
            facility_id   uuid NOT NULL,
            source_type   text NOT NULL,      -- inbound_receipt | transfer
            source_id     uuid NOT NULL,
            source_number text NOT NULL,
            completed_at  timestamptz,
            completed_by  text,
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, number)
        )
        """
    )
    op.execute(
        "CREATE INDEX inspections_source_idx ON workflow.inspections (tenant_id, source_type, source_id)"
    )
    op.execute(
        f"""
        CREATE TABLE workflow.inspection_lines (
            tenant_id       uuid    NOT NULL,
            inspection_id   uuid    NOT NULL,
            line_no         integer NOT NULL,
            stock_item_id   uuid    NOT NULL,
            code            text    NOT NULL,
            sku_id          uuid    NOT NULL,
            facility_id     uuid    NOT NULL,
            store_id        uuid    NOT NULL,
            quantity        {_QTY}  NOT NULL CHECK (quantity > 0),
            passed_quantity {_QTY},
            failed_quantity {_QTY},
            reason_code     text,
            notes           text,
            PRIMARY KEY (tenant_id, inspection_id, line_no),
            FOREIGN KEY (tenant_id, inspection_id) REFERENCES workflow.inspections (tenant_id, id),
            CHECK ((passed_quantity IS NULL) = (failed_quantity IS NULL)),
            CHECK (passed_quantity IS NULL OR passed_quantity + failed_quantity = quantity)
        )
        """
    )

    # --- stock issues (P2-F03) ----------------------------------------------------------------------
    op.execute(
        f"""
        CREATE TABLE workflow.issues (
            {_DOCUMENT}
            status       text NOT NULL CHECK (status IN ('draft', 'submitted', 'reserving', 'approved',
                                          'fulfilling', 'fulfilled', 'releasing', 'cancelled')),
            facility_id  uuid NOT NULL,
            store_id     uuid,
            strategy     text NOT NULL CHECK (strategy IN ('fefo', 'fifo')),
            cost_center  text,
            needed_by    date,
            notes        text,
            approved_by  text,
            approved_at  timestamptz,
            fulfilled_at timestamptz,
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, number)
        )
        """
    )
    op.execute(
        f"""
        CREATE TABLE workflow.issue_lines (
            tenant_id          uuid    NOT NULL,
            issue_id           uuid    NOT NULL,
            line_no            integer NOT NULL,
            sku_id             uuid    NOT NULL,
            quantity           {_QTY}  NOT NULL CHECK (quantity > 0),
            fulfilled_quantity {_QTY}  NOT NULL DEFAULT 0,
            PRIMARY KEY (tenant_id, issue_id, line_no),
            UNIQUE (tenant_id, issue_id, sku_id),
            FOREIGN KEY (tenant_id, issue_id) REFERENCES workflow.issues (tenant_id, id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        f"""
        CREATE TABLE workflow.issue_reservations (
            tenant_id     uuid   NOT NULL,
            id            uuid   NOT NULL,   -- inventory's reservation id
            issue_id      uuid   NOT NULL,
            stock_item_id uuid   NOT NULL,
            code          text   NOT NULL,
            sku_id        uuid   NOT NULL,
            facility_id   uuid   NOT NULL,
            store_id      uuid   NOT NULL,
            quantity      {_QTY} NOT NULL,
            open_quantity {_QTY} NOT NULL,
            status        text   NOT NULL,
            expiry_date   date,
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, issue_id) REFERENCES workflow.issues (tenant_id, id)
        )
        """
    )
    op.execute(
        "CREATE INDEX issue_reservations_issue_idx ON workflow.issue_reservations (tenant_id, issue_id)"
    )

    # --- transfer routes and transfers (P2-F04) -----------------------------------------------------
    op.execute(
        """
        CREATE TABLE workflow.transfer_routes (
            tenant_id              uuid        NOT NULL,
            id                     uuid        NOT NULL,
            code                   text        NOT NULL,
            name                   text        NOT NULL,
            src_store_kind         text,
            src_store_id           uuid,
            src_facility_id        uuid,
            dst_store_kind         text,
            dst_store_id           uuid,
            dst_facility_id        uuid,
            requires_approval_role text CHECK (requires_approval_role IN ('supervisor', 'tenant_admin')),
            re_qc                  boolean     NOT NULL DEFAULT false,
            allow_reverse          boolean     NOT NULL DEFAULT false,
            enabled                boolean     NOT NULL DEFAULT true,
            version                integer     NOT NULL DEFAULT 1,
            created_by             text        NOT NULL,
            updated_by             text        NOT NULL,
            created_at             timestamptz NOT NULL DEFAULT now(),
            updated_at             timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, code)
        )
        """
    )
    op.execute(
        f"""
        CREATE TABLE workflow.transfers (
            {_DOCUMENT}
            status                 text NOT NULL CHECK (status IN ('draft', 'approved', 'shipping',
                                       'in_transit', 'receiving', 'received', 'cancelled')),
            kind                   text NOT NULL
                                   CHECK (kind IN ('relocation', 'custody', 'relocation_custody')),
            route_id               uuid NOT NULL,
            from_facility_id       uuid NOT NULL,
            from_store_id          uuid NOT NULL,
            to_facility_id         uuid NOT NULL,
            to_store_id            uuid NOT NULL,
            reason                 text,
            re_qc                  boolean NOT NULL,
            requires_approval_role text,
            approved_by            text,
            approved_at            timestamptz,
            shipped_at             timestamptz,
            received_at            timestamptz,
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, number),
            FOREIGN KEY (tenant_id, route_id) REFERENCES workflow.transfer_routes (tenant_id, id),
            CHECK (from_facility_id <> to_facility_id OR from_store_id <> to_store_id)
        )
        """
    )
    op.execute(
        f"""
        CREATE TABLE workflow.transfer_lines (
            tenant_id     uuid    NOT NULL,
            transfer_id   uuid    NOT NULL,
            line_no       integer NOT NULL,
            sku_id        uuid    NOT NULL,
            stock_item_id uuid,
            qc_status     text    NOT NULL CHECK (qc_status IN ('pending', 'passed', 'failed')),
            quantity      {_QTY}  NOT NULL CHECK (quantity > 0),
            PRIMARY KEY (tenant_id, transfer_id, line_no),
            FOREIGN KEY (tenant_id, transfer_id) REFERENCES workflow.transfers (tenant_id, id)
                ON DELETE CASCADE
        )
        """
    )
    op.execute(
        f"""
        CREATE TABLE workflow.transfer_transit (
            tenant_id     uuid   NOT NULL,
            id            uuid   NOT NULL,   -- inventory's transit id
            transfer_id   uuid   NOT NULL,
            stock_item_id uuid   NOT NULL,
            code          text   NOT NULL,
            sku_id        uuid   NOT NULL,
            qc_status     text   NOT NULL,
            quantity      {_QTY} NOT NULL,
            status        text   NOT NULL,
            expiry_date   date,
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, transfer_id) REFERENCES workflow.transfers (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX transfer_transit_idx ON workflow.transfer_transit (tenant_id, transfer_id)")


def downgrade() -> None:
    for table in (
        "transfer_transit",
        "transfer_lines",
        "transfers",
        "transfer_routes",
        "issue_reservations",
        "issue_lines",
        "issues",
        "inspection_lines",
        "inspections",
        "receipt_lines",
        "receipts",
        "stores",
        "facilities",
        "skus",
        "uoms",
        "code_counters",
    ):
        op.execute(f"DROP TABLE IF EXISTS workflow.{table}")
    drop_inbox_table(op, "workflow")
