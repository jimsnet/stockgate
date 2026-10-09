"""local master-data copies, tenant profile and commerce settings

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-09
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE commerce.uoms (
            tenant_id uuid NOT NULL,
            id uuid NOT NULL,
            code text NOT NULL,
            decimal_places integer NOT NULL,
            status text NOT NULL,
            version integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        );
        CREATE INDEX uoms_code_idx ON commerce.uoms (tenant_id, code);

        CREATE TABLE commerce.skus (
            tenant_id uuid NOT NULL,
            id uuid NOT NULL,
            sku_code text NOT NULL,
            name text NOT NULL,
            item_type text NOT NULL,
            tracking_mode text NOT NULL,
            base_uom_code text NOT NULL,
            tax_category text,
            hsn_code text,
            purchase_price numeric(18, 4),
            sale_price numeric(18, 4),
            status text NOT NULL,
            version integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        );

        CREATE TABLE commerce.suppliers (
            tenant_id uuid NOT NULL,
            id uuid NOT NULL,
            code text NOT NULL,
            name text NOT NULL,
            tax_id text,
            address text,
            currency text,
            payment_terms_days integer,
            status text NOT NULL,
            version integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        );

        CREATE TABLE commerce.customers (
            tenant_id uuid NOT NULL,
            id uuid NOT NULL,
            code text NOT NULL,
            name text NOT NULL,
            tax_id text,
            billing_address text,
            shipping_address text,
            email text,
            phone text,
            currency text,
            payment_terms_days integer,
            credit_limit numeric(18, 2),
            status text NOT NULL,
            version integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        );

        CREATE TABLE commerce.facilities (
            tenant_id uuid NOT NULL,
            id uuid NOT NULL,
            code text NOT NULL,
            name text NOT NULL,
            path text NOT NULL,
            tax_id text,
            address text,
            status text NOT NULL,
            version integer NOT NULL,
            PRIMARY KEY (tenant_id, id)
        );

        CREATE TABLE commerce.tenant_profile (
            tenant_id uuid PRIMARY KEY,
            company_name text NOT NULL,
            country text NOT NULL,
            base_currency text NOT NULL,
            timezone text NOT NULL DEFAULT 'UTC',
            version integer NOT NULL
        );

        CREATE TABLE commerce.settings (
            tenant_id uuid PRIMARY KEY,
            values jsonb NOT NULL,
            version integer NOT NULL DEFAULT 1,
            updated_by text,
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        """
    )


def downgrade() -> None:
    for table in ("settings", "tenant_profile", "facilities", "customers", "suppliers", "skus", "uoms"):
        op.execute(f"DROP TABLE IF EXISTS commerce.{table}")
