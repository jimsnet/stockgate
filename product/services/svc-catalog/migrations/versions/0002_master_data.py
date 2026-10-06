"""master data: facilities, stores, departments, units of measure, SKUs

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-06

Conventions: every row carries ``tenant_id`` and every foreign key is composite with ``tenant_id`` so a
row can never point at another tenant's data. Codes are stored upper-case (CHECK) so plain unique
indexes are case-insensitive in effect and facility paths compare exactly with token scopes.
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

_AUDIT = """
            version     integer     NOT NULL DEFAULT 1,
            created_at  timestamptz NOT NULL DEFAULT now(),
            updated_at  timestamptz NOT NULL DEFAULT now(),
            created_by  text,
            updated_by  text
"""


def upgrade() -> None:
    # Marks tenants whose defaults (store kinds, default store, units) were created.
    op.execute(
        """
        CREATE TABLE catalog.tenant_defaults (
            tenant_id uuid PRIMARY KEY,
            seeded_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )

    op.execute(
        f"""
        CREATE TABLE catalog.facilities (
            id          uuid PRIMARY KEY,
            tenant_id   uuid NOT NULL,
            code        text NOT NULL CHECK (code = upper(code) AND code ~ '^[A-Z0-9][A-Z0-9_-]{{0,31}}$'),
            name        text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
            type        text NOT NULL CHECK (type IN ('site', 'warehouse', 'zone', 'rack', 'bin')),
            parent_id   uuid,
            path        text NOT NULL COLLATE "C",   -- dotted codes from the root, e.g. WH-01.A.R3
            timezone    text,
            status      text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
            {_AUDIT},
            UNIQUE (tenant_id, id),
            UNIQUE (tenant_id, code),
            UNIQUE (tenant_id, path),
            FOREIGN KEY (tenant_id, parent_id) REFERENCES catalog.facilities (tenant_id, id),
            CHECK (parent_id IS NULL OR parent_id <> id)
        )
        """
    )
    op.execute("CREATE INDEX facilities_parent_idx ON catalog.facilities (tenant_id, parent_id)")
    op.execute("CREATE INDEX facilities_path_idx ON catalog.facilities (tenant_id, path text_pattern_ops)")

    op.execute(
        f"""
        CREATE TABLE catalog.departments (
            id        uuid PRIMARY KEY,
            tenant_id uuid NOT NULL,
            code      text NOT NULL CHECK (code = upper(code) AND code ~ '^[A-Z0-9][A-Z0-9_-]{{0,31}}$'),
            name      text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
            status    text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
            {_AUDIT},
            UNIQUE (tenant_id, id),
            UNIQUE (tenant_id, code)
        )
        """
    )

    # Store kinds are tenant configuration (a vocabulary), seeded with common defaults per tenant.
    op.execute(
        f"""
        CREATE TABLE catalog.store_kinds (
            id                  uuid PRIMARY KEY,
            tenant_id           uuid NOT NULL,
            code                text NOT NULL CHECK (code ~ '^[a-z][a-z0-9_]{{0,31}}$'),
            name                text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
            default_allocatable boolean NOT NULL DEFAULT true,
            status              text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
            {_AUDIT},
            UNIQUE (tenant_id, id),
            UNIQUE (tenant_id, code)
        )
        """
    )

    op.execute(
        f"""
        CREATE TABLE catalog.stores (
            id            uuid PRIMARY KEY,
            tenant_id     uuid NOT NULL,
            code          text NOT NULL CHECK (code = upper(code) AND code ~ '^[A-Z0-9][A-Z0-9_-]{{0,31}}$'),
            name          text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
            kind_code     text NOT NULL,
            department_id uuid,
            allocatable   boolean NOT NULL DEFAULT true,
            is_default    boolean NOT NULL DEFAULT false,
            status        text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
            {_AUDIT},
            UNIQUE (tenant_id, id),
            UNIQUE (tenant_id, code),
            FOREIGN KEY (tenant_id, kind_code) REFERENCES catalog.store_kinds (tenant_id, code),
            FOREIGN KEY (tenant_id, department_id) REFERENCES catalog.departments (tenant_id, id),
            CHECK (NOT is_default OR (allocatable AND status = 'active'))
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX stores_one_default_uq ON catalog.stores (tenant_id) WHERE is_default")

    op.execute(
        f"""
        CREATE TABLE catalog.uoms (
            id             uuid PRIMARY KEY,
            tenant_id      uuid NOT NULL,
            code           text NOT NULL
                           CHECK (code = upper(code) AND code ~ '^[A-Z0-9][A-Z0-9_./-]{{0,15}}$'),
            name           text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 100),
            decimal_places smallint NOT NULL DEFAULT 0 CHECK (decimal_places BETWEEN 0 AND 6),
            status         text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
            {_AUDIT},
            UNIQUE (tenant_id, id),
            UNIQUE (tenant_id, code)
        )
        """
    )

    op.execute(
        f"""
        CREATE TABLE catalog.skus (
            id                uuid PRIMARY KEY,
            tenant_id         uuid NOT NULL,
            sku_code          text NOT NULL CHECK (sku_code = upper(sku_code)
                                                   AND sku_code ~ '^[A-Z0-9][A-Z0-9._/-]{{0,63}}$'),
            name              text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
            description       text CHECK (length(description) <= 2000),
            category          text CHECK (length(category) <= 100),
            tracking_mode     text NOT NULL
                              CHECK (tracking_mode IN ('lot_quantity', 'serialized_item', 'expiry_group')),
            serialize_on      text CHECK (serialize_on IN ('receive', 'demand')),
            base_uom_id       uuid NOT NULL,
            shelf_life_days   integer CHECK (shelf_life_days BETWEEN 1 AND 36500),
            default_block_size integer CHECK (default_block_size BETWEEN 2 AND 100000),
            requires_qc       boolean NOT NULL DEFAULT true,
            re_qc_on_transfer boolean NOT NULL DEFAULT false,
            status            text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
            {_AUDIT},
            UNIQUE (tenant_id, id),
            UNIQUE (tenant_id, sku_code),
            FOREIGN KEY (tenant_id, base_uom_id) REFERENCES catalog.uoms (tenant_id, id),
            -- serialize_on is the QR policy of serialized SKUs and only theirs (ADR-012)
            CHECK ((tracking_mode = 'serialized_item') = (serialize_on IS NOT NULL)),
            -- lot_quantity SKUs are not tracked per pack
            CHECK (tracking_mode <> 'lot_quantity' OR default_block_size IS NULL)
        )
        """
    )
    op.execute("CREATE INDEX skus_category_idx ON catalog.skus (tenant_id, category)")


def downgrade() -> None:
    for table in ("skus", "uoms", "stores", "store_kinds", "departments", "facilities", "tenant_defaults"):
        op.execute(f"DROP TABLE IF EXISTS catalog.{table}")
