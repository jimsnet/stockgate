"""commercial master data: customers; tax and address fields on suppliers, SKUs and facilities

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-09

Orders, invoices and tax are computed by svc-commerce; the catalog only keeps the master values (tax
registration, address with its region, currency, payment terms, credit limit, tax category, HSN code, prices).
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE catalog.suppliers
            ADD COLUMN tax_id text,
            ADD COLUMN address jsonb,
            ADD COLUMN currency text CHECK (currency ~ '^[A-Z]{3}$'),
            ADD COLUMN payment_terms_days integer CHECK (payment_terms_days BETWEEN 0 AND 365);

        ALTER TABLE catalog.skus
            ADD COLUMN tax_category text,
            ADD COLUMN hsn_code text CHECK (hsn_code ~ '^[0-9]{4,8}$'),
            ADD COLUMN purchase_price numeric(18, 4) CHECK (purchase_price >= 0),
            ADD COLUMN sale_price numeric(18, 4) CHECK (sale_price >= 0);

        ALTER TABLE catalog.facilities
            ADD COLUMN tax_id text,
            ADD COLUMN address jsonb;

        CREATE TABLE catalog.customers (
            tenant_id uuid NOT NULL,
            id uuid NOT NULL,
            code text NOT NULL,
            name text NOT NULL,
            contact_name text,
            email text,
            phone text,
            notes text,
            tax_id text,
            billing_address jsonb,
            shipping_address jsonb,
            currency text CHECK (currency ~ '^[A-Z]{3}$'),
            payment_terms_days integer CHECK (payment_terms_days BETWEEN 0 AND 365),
            credit_limit numeric(18, 2) CHECK (credit_limit >= 0),
            status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
            version integer NOT NULL DEFAULT 1,
            created_by text,
            updated_by text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, code)
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS catalog.customers;
        ALTER TABLE catalog.facilities DROP COLUMN IF EXISTS address, DROP COLUMN IF EXISTS tax_id;
        ALTER TABLE catalog.skus DROP COLUMN IF EXISTS sale_price, DROP COLUMN IF EXISTS purchase_price,
            DROP COLUMN IF EXISTS hsn_code, DROP COLUMN IF EXISTS tax_category;
        ALTER TABLE catalog.suppliers DROP COLUMN IF EXISTS payment_terms_days,
            DROP COLUMN IF EXISTS currency, DROP COLUMN IF EXISTS address, DROP COLUMN IF EXISTS tax_id;
        """
    )
