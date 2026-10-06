"""registry: stock codes, where the stock is, open documents, catalog copy, label print audit

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-06

Everything here is a projection of other services' events (inventory, catalog, workflow) except the label
print audit. A scan resolves a code against it without calling another service.
"""

from alembic import op
from wms_common.consumer import create_inbox_table, drop_inbox_table

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"


def upgrade() -> None:
    create_inbox_table(op, "qr")
    op.execute(
        """
        CREATE TABLE qr.skus (
            tenant_id uuid NOT NULL, id uuid NOT NULL, sku_code text NOT NULL, name text NOT NULL,
            tracking_mode text NOT NULL, base_uom_code text NOT NULL, requires_qc boolean NOT NULL,
            status text NOT NULL, version integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX skus_code_idx ON qr.skus (tenant_id, sku_code)")
    op.execute(
        """
        CREATE TABLE qr.facilities (
            tenant_id uuid NOT NULL, id uuid NOT NULL, code text NOT NULL, name text NOT NULL,
            path text NOT NULL COLLATE "C", status text NOT NULL, version integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE qr.stores (
            tenant_id uuid NOT NULL, id uuid NOT NULL, code text NOT NULL, name text NOT NULL,
            kind_code text NOT NULL, status text NOT NULL, version integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    # Every code inventory created: packs (no stock of their own) and stock items (lot, group, unit).
    op.execute(
        """
        CREATE TABLE qr.stock_codes (
            tenant_id     uuid        NOT NULL,
            code          text        NOT NULL,
            kind          text        NOT NULL CHECK (kind IN ('pack', 'lot', 'expiry_group', 'serial_item')),
            target_id     uuid        NOT NULL,
            sku_id        uuid        NOT NULL,
            pack_id       uuid,
            unit_index    integer,
            expiry_date   date,
            created_at    timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, code)
        )
        """
    )
    op.execute("CREATE INDEX stock_codes_target_idx ON qr.stock_codes (tenant_id, target_id)")
    op.execute(
        "CREATE INDEX stock_codes_pack_idx ON qr.stock_codes (tenant_id, pack_id) WHERE pack_id IS NOT NULL"
    )
    # Quantity per stock item, position and QC status: the sum of inventory's movements (order-independent).
    op.execute(
        f"""
        CREATE TABLE qr.holdings (
            tenant_id     uuid    NOT NULL,
            stock_item_id uuid    NOT NULL,
            facility_id   uuid    NOT NULL,
            store_id      uuid    NOT NULL,
            qc_status     text    NOT NULL,
            quantity      {_QTY}  NOT NULL,
            PRIMARY KEY (tenant_id, stock_item_id, facility_id, store_id, qc_status)
        )
        """
    )
    op.execute(
        f"""
        CREATE TABLE qr.reservations (
            tenant_id     uuid    NOT NULL,
            id            uuid    NOT NULL,
            stock_item_id uuid    NOT NULL,
            facility_id   uuid    NOT NULL,
            store_id      uuid    NOT NULL,
            document_type text    NOT NULL,
            document_id   uuid    NOT NULL,
            open_quantity {_QTY}  NOT NULL,
            status        text    NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX reservations_item_idx ON qr.reservations (tenant_id, stock_item_id)")
    op.execute(
        f"""
        CREATE TABLE qr.transit (
            tenant_id        uuid    NOT NULL,
            id               uuid    NOT NULL,
            stock_item_id    uuid    NOT NULL,
            document_id      uuid    NOT NULL,
            from_facility_id uuid    NOT NULL,
            to_facility_id   uuid    NOT NULL,
            to_store_id      uuid    NOT NULL,
            quantity         {_QTY}  NOT NULL,
            status           text    NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX transit_item_idx ON qr.transit (tenant_id, stock_item_id)")
    # Workflow documents (number and status) from workflow.document_status_changed.
    op.execute(
        """
        CREATE TABLE qr.documents (
            tenant_id     uuid        NOT NULL,
            id            uuid        NOT NULL,
            document_type text        NOT NULL,
            number        text        NOT NULL,
            status        text        NOT NULL,
            changed_at    timestamptz NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE qr.label_prints (
            tenant_id   uuid        NOT NULL,
            id          uuid        NOT NULL,
            template    text        NOT NULL,
            copies      integer     NOT NULL,
            codes       text[]      NOT NULL,
            reprint     boolean     NOT NULL,
            reason      text,
            printed_by  text        NOT NULL,
            printed_at  timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX label_prints_codes_idx ON qr.label_prints USING gin (codes)")
    op.execute("CREATE INDEX label_prints_time_idx ON qr.label_prints (tenant_id, printed_at DESC)")


def downgrade() -> None:
    for table in (
        "label_prints", "documents", "transit", "reservations", "holdings", "stock_codes", "stores",
        "facilities", "skus",
    ):  # fmt: skip
        op.execute(f"DROP TABLE IF EXISTS qr.{table}")
    drop_inbox_table(op, "qr")
