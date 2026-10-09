"""tax engine: regimes per country, regions, categories with dated rates, components with supply rules

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-09

A category's rate is split into components by the place of supply: a component applies to supplies within one
region (intra_region, e.g. CGST and SGST at half the rate each), between regions (inter_region, e.g. IGST at
the full rate) or always (e.g. a flat VAT).
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE commerce.tax_regimes (
            tenant_id uuid NOT NULL,
            country text NOT NULL CHECK (country ~ '^[A-Z]{2}$'),
            name text NOT NULL,
            -- sales invoice totals are rounded to a multiple of this (1.00 = whole rupees); 0.01 = none
            total_rounding numeric(6, 2) NOT NULL DEFAULT 0.01 CHECK (total_rounding > 0),
            version integer NOT NULL DEFAULT 1,
            updated_by text,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, country)
        );

        CREATE TABLE commerce.tax_regions (
            tenant_id uuid NOT NULL,
            country text NOT NULL,
            code text NOT NULL,
            name text NOT NULL,
            PRIMARY KEY (tenant_id, country, code)
        );

        CREATE TABLE commerce.tax_components (
            tenant_id uuid NOT NULL,
            country text NOT NULL,
            code text NOT NULL,
            name text NOT NULL,
            rule text NOT NULL CHECK (rule IN ('intra_region', 'inter_region', 'always')),
            share numeric(7, 4) NOT NULL CHECK (share > 0 AND share <= 1),
            position integer NOT NULL DEFAULT 0,
            PRIMARY KEY (tenant_id, country, code)
        );

        CREATE TABLE commerce.tax_categories (
            tenant_id uuid NOT NULL,
            country text NOT NULL,
            code text NOT NULL,
            name text NOT NULL,
            description text,
            status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
            PRIMARY KEY (tenant_id, country, code)
        );

        CREATE TABLE commerce.tax_rates (
            tenant_id uuid NOT NULL,
            id uuid NOT NULL,
            country text NOT NULL,
            category_code text NOT NULL,
            rate numeric(7, 4) NOT NULL CHECK (rate >= 0 AND rate <= 100),
            valid_from date NOT NULL,
            valid_to date,
            status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
            created_by text,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, country, category_code)
                REFERENCES commerce.tax_categories (tenant_id, country, code),
            CHECK (valid_to IS NULL OR valid_to >= valid_from)
        );
        CREATE INDEX tax_rates_lookup_idx
            ON commerce.tax_rates (tenant_id, country, category_code, valid_from);
        """
    )


def downgrade() -> None:
    for table in ("tax_rates", "tax_categories", "tax_components", "tax_regions", "tax_regimes"):
        op.execute(f"DROP TABLE IF EXISTS commerce.{table}")
