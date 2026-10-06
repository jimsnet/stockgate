"""stock: local catalog copy, stock items, packs, holdings, ledger, transactions, reservations

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-06

Model (ADR-004, ADR-012):

* ``skus``, ``uoms``, ``facilities``, ``stores`` are a local copy of catalog master data, kept current from
  ``wms.catalog.events`` (inventory cannot read the catalog schema). Only the fields inventory needs.
* A **stock item** is what allocation picks and what carries expiry: a lot (``lot_quantity`` SKUs), an
  expiry group inside a pack (``expiry_group`` SKUs, and serialized SKUs before their units get codes), or
  one serial unit. A **pack** is only a container; its quantity and expiry are derived from its items.
* A **holding** is the quantity of one stock item at one position (facility, store) in one QC state.
  Balances are a view over holdings, so they can never drift from them.
* Every quantity change is a ledger entry (append-only) belonging to an idempotent transaction.
"""

from alembic import op
from wms_common.consumer import create_inbox_table, drop_inbox_table

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"


def upgrade() -> None:
    create_inbox_table(op, "inventory")

    # --- local copy of catalog master data (upserted by version from catalog events) -----------------
    op.execute(
        """
        CREATE TABLE inventory.uoms (
            tenant_id      uuid     NOT NULL,
            id             uuid     NOT NULL,
            code           text     NOT NULL,
            decimal_places smallint NOT NULL,
            status         text     NOT NULL,
            version        integer  NOT NULL,
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, code)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE inventory.skus (
            tenant_id          uuid    NOT NULL,
            id                 uuid    NOT NULL,
            sku_code           text    NOT NULL,
            name               text    NOT NULL,
            tracking_mode      text    NOT NULL,
            serialize_on       text,
            base_uom_code      text    NOT NULL,
            shelf_life_days    integer,
            default_block_size integer,
            requires_qc        boolean NOT NULL,
            re_qc_on_transfer  boolean NOT NULL,
            status             text    NOT NULL,
            version            integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE inventory.facilities (
            tenant_id uuid    NOT NULL,
            id        uuid    NOT NULL,
            code      text    NOT NULL,
            name      text    NOT NULL,
            type      text    NOT NULL,
            path      text    NOT NULL COLLATE "C",
            status    text    NOT NULL,
            version   integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX facilities_path_idx ON inventory.facilities (tenant_id, path text_pattern_ops)")
    op.execute(
        """
        CREATE TABLE inventory.stores (
            tenant_id   uuid    NOT NULL,
            id          uuid    NOT NULL,
            code        text    NOT NULL,
            name        text    NOT NULL,
            kind_code   text    NOT NULL,
            allocatable boolean NOT NULL,
            is_default  boolean NOT NULL,
            status      text    NOT NULL,
            version     integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        )
        """
    )

    # --- transactions and the ledger --------------------------------------------------------------------
    op.execute(
        """
        CREATE TABLE inventory.transactions (
            tenant_id       uuid        NOT NULL,
            id              uuid        NOT NULL,
            idempotency_key text        NOT NULL,
            kind            text        NOT NULL CHECK (kind IN ('receipt', 'qc', 'consumption',
                                        'adjustment', 'serialize', 'reserve', 'release')),
            document_type   text,
            document_id     uuid,
            reason          text,
            request_hash    text        NOT NULL,
            result          jsonb,
            actor           text        NOT NULL,
            occurred_at     timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, idempotency_key)
        )
        """
    )
    op.execute(
        "CREATE INDEX transactions_document_idx ON inventory.transactions "
        "(tenant_id, document_type, document_id)"
    )

    op.execute(
        """
        CREATE TABLE inventory.code_counters (
            tenant_id uuid   NOT NULL,
            name      text   NOT NULL,
            value     bigint NOT NULL,
            PRIMARY KEY (tenant_id, name)
        )
        """
    )

    # --- stock identity -----------------------------------------------------------------------------
    op.execute(
        f"""
        CREATE TABLE inventory.packs (
            tenant_id         uuid        NOT NULL,
            id                uuid        NOT NULL,
            sku_id            uuid        NOT NULL,
            code              text        NOT NULL,   -- base code B; units are B-1..B-N, groups B-G1..
            received_quantity {_QTY}      NOT NULL CHECK (received_quantity > 0),
            transaction_id    uuid        NOT NULL,
            received_at       timestamptz NOT NULL,
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, code),
            FOREIGN KEY (tenant_id, sku_id) REFERENCES inventory.skus (tenant_id, id),
            FOREIGN KEY (tenant_id, transaction_id) REFERENCES inventory.transactions (tenant_id, id)
        )
        """
    )
    op.execute("CREATE INDEX packs_sku_idx ON inventory.packs (tenant_id, sku_id, received_at)")

    op.execute(
        """
        CREATE TABLE inventory.stock_items (
            tenant_id      uuid        NOT NULL,
            id             uuid        NOT NULL,
            sku_id         uuid        NOT NULL,
            kind           text        NOT NULL CHECK (kind IN ('lot', 'expiry_group', 'serial_item')),
            code           text        NOT NULL,
            pack_id        uuid,
            unit_index     integer     CHECK (unit_index >= 1),
            expiry_date    date,
            received_at    timestamptz NOT NULL,
            transaction_id uuid        NOT NULL,
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, sku_id) REFERENCES inventory.skus (tenant_id, id),
            FOREIGN KEY (tenant_id, pack_id) REFERENCES inventory.packs (tenant_id, id),
            FOREIGN KEY (tenant_id, transaction_id) REFERENCES inventory.transactions (tenant_id, id),
            CHECK ((kind = 'lot') = (pack_id IS NULL)),
            CHECK ((kind = 'serial_item') = (unit_index IS NOT NULL))
        )
        """
    )
    # Lot numbers come from suppliers and repeat across SKUs; pack-derived codes are unique per tenant.
    op.execute(
        "CREATE UNIQUE INDEX stock_items_lot_uq ON inventory.stock_items (tenant_id, sku_id, code) "
        "WHERE kind = 'lot'"
    )
    op.execute(
        "CREATE UNIQUE INDEX stock_items_code_uq ON inventory.stock_items (tenant_id, code) "
        "WHERE kind <> 'lot'"
    )
    op.execute(
        "CREATE UNIQUE INDEX stock_items_unit_uq ON inventory.stock_items (tenant_id, pack_id, unit_index) "
        "WHERE unit_index IS NOT NULL"
    )
    op.execute("CREATE INDEX stock_items_pack_idx ON inventory.stock_items (tenant_id, pack_id)")

    op.execute(
        f"""
        CREATE TABLE inventory.holdings (
            tenant_id     uuid        NOT NULL,
            id            uuid        NOT NULL,
            stock_item_id uuid        NOT NULL,
            sku_id        uuid        NOT NULL,
            facility_id   uuid        NOT NULL,
            store_id      uuid        NOT NULL,
            qc_status     text        NOT NULL CHECK (qc_status IN ('pending', 'passed', 'failed')),
            quantity      {_QTY}      NOT NULL CHECK (quantity >= 0),
            reserved      {_QTY}      NOT NULL DEFAULT 0,
            updated_at    timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, stock_item_id, facility_id, store_id, qc_status),
            FOREIGN KEY (tenant_id, stock_item_id) REFERENCES inventory.stock_items (tenant_id, id),
            FOREIGN KEY (tenant_id, facility_id) REFERENCES inventory.facilities (tenant_id, id),
            FOREIGN KEY (tenant_id, store_id) REFERENCES inventory.stores (tenant_id, id),
            -- only QC-cleared stock can be reserved, and never more than is there
            CHECK (reserved >= 0 AND reserved <= quantity AND (qc_status = 'passed' OR reserved = 0))
        )
        """
    )
    op.execute(
        "CREATE INDEX holdings_position_idx ON inventory.holdings (tenant_id, sku_id, facility_id, store_id)"
    )

    op.execute(
        f"""
        CREATE TABLE inventory.ledger_entries (
            tenant_id      uuid        NOT NULL,
            id             uuid        NOT NULL,
            transaction_id uuid        NOT NULL,
            occurred_at    timestamptz NOT NULL,
            sku_id         uuid        NOT NULL,
            stock_item_id  uuid        NOT NULL,
            facility_id    uuid        NOT NULL,
            store_id       uuid        NOT NULL,
            qc_status      text        NOT NULL,
            direction      text        NOT NULL CHECK (direction IN ('in', 'out')),
            quantity       {_QTY}      NOT NULL CHECK (quantity > 0),
            kind           text        NOT NULL,
            document_type  text,
            document_id    uuid,
            actor          text        NOT NULL,
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, transaction_id) REFERENCES inventory.transactions (tenant_id, id),
            FOREIGN KEY (tenant_id, stock_item_id) REFERENCES inventory.stock_items (tenant_id, id)
        )
        """
    )
    op.execute(
        "CREATE INDEX ledger_sku_idx ON inventory.ledger_entries (tenant_id, sku_id, occurred_at DESC)"
    )
    op.execute("CREATE INDEX ledger_item_idx ON inventory.ledger_entries (tenant_id, stock_item_id)")
    op.execute("CREATE INDEX ledger_transaction_idx ON inventory.ledger_entries (tenant_id, transaction_id)")
    op.execute(
        "CREATE INDEX ledger_document_idx ON inventory.ledger_entries (tenant_id, document_type, document_id)"
    )
    # History is never rewritten: corrections are new (compensating) entries.
    op.execute(
        """
        CREATE FUNCTION inventory.ledger_is_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'inventory.ledger_entries is append-only';
        END $$
        """
    )
    op.execute(
        "CREATE TRIGGER ledger_append_only BEFORE UPDATE OR DELETE ON inventory.ledger_entries "
        "FOR EACH ROW EXECUTE FUNCTION inventory.ledger_is_append_only()"
    )

    op.execute(
        f"""
        CREATE TABLE inventory.reservations (
            tenant_id      uuid        NOT NULL,
            id             uuid        NOT NULL,
            holding_id     uuid        NOT NULL,
            stock_item_id  uuid        NOT NULL,
            sku_id         uuid        NOT NULL,
            facility_id    uuid        NOT NULL,
            store_id       uuid        NOT NULL,
            quantity       {_QTY}      NOT NULL CHECK (quantity > 0),
            open_quantity  {_QTY}      NOT NULL CHECK (open_quantity >= 0 AND open_quantity <= quantity),
            status         text        NOT NULL CHECK (status IN ('active', 'released', 'consumed')),
            document_type  text        NOT NULL,
            document_id    uuid        NOT NULL,
            transaction_id uuid        NOT NULL,
            created_at     timestamptz NOT NULL DEFAULT now(),
            closed_at      timestamptz,
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, holding_id) REFERENCES inventory.holdings (tenant_id, id),
            FOREIGN KEY (tenant_id, transaction_id) REFERENCES inventory.transactions (tenant_id, id),
            CHECK ((status = 'active') = (open_quantity > 0))
        )
        """
    )
    op.execute(
        "CREATE INDEX reservations_document_idx ON inventory.reservations "
        "(tenant_id, document_type, document_id)"
    )

    # Expired stock and stock in a non-allocatable store (archive) stay on hand but are not available.
    op.execute(
        """
        CREATE VIEW inventory.balances AS
        SELECT h.tenant_id, h.sku_id, h.facility_id, h.store_id,
               sum(h.quantity) AS on_hand,
               coalesce(sum(h.quantity) FILTER (WHERE h.qc_status = 'pending'), 0) AS pending_qc,
               coalesce(sum(h.quantity) FILTER (WHERE h.qc_status = 'failed'), 0) AS qc_failed,
               sum(h.reserved) AS reserved,
               coalesce(sum(h.quantity) FILTER (
                   WHERE h.qc_status = 'passed' AND i.expiry_date < current_date), 0) AS expired,
               coalesce(sum(h.quantity - h.reserved) FILTER (
                   WHERE h.qc_status = 'passed' AND s.allocatable AND s.status = 'active'
                     AND (i.expiry_date IS NULL OR i.expiry_date >= current_date)), 0) AS available
        FROM inventory.holdings h
        JOIN inventory.stock_items i ON i.tenant_id = h.tenant_id AND i.id = h.stock_item_id
        JOIN inventory.stores s ON s.tenant_id = h.tenant_id AND s.id = h.store_id
        GROUP BY h.tenant_id, h.sku_id, h.facility_id, h.store_id
        HAVING sum(h.quantity) > 0
        """
    )


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS inventory.balances")
    op.execute("DROP TABLE IF EXISTS inventory.reservations")
    op.execute("DROP TABLE IF EXISTS inventory.ledger_entries")
    op.execute("DROP FUNCTION IF EXISTS inventory.ledger_is_append_only()")
    for table in (
        "holdings",
        "stock_items",
        "packs",
        "code_counters",
        "transactions",
        "stores",
        "facilities",
        "skus",
        "uoms",
    ):
        op.execute(f"DROP TABLE IF EXISTS inventory.{table}")
    drop_inbox_table(op, "inventory")
