"""tenants, branding, feature flags, outbox

Revision ID: 0001
Revises:
Create Date: 2026-10-06
"""

from alembic import op
from wms_common.outbox import create_outbox_table, drop_outbox_table

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # citext lives in `public` (installed once at database creation); qualify it explicitly.
    op.execute(
        """
        CREATE TABLE platform.tenants (
            id               uuid PRIMARY KEY,
            code             public.citext NOT NULL UNIQUE,
            name             text        NOT NULL,
            status           text        NOT NULL DEFAULT 'active'
                             CHECK (status IN ('active', 'suspended')),
            default_locale   text        NOT NULL DEFAULT 'en' CHECK (default_locale IN ('en', 'hi', 'ar')),
            default_timezone text        NOT NULL DEFAULT 'UTC',
            created_at       timestamptz NOT NULL DEFAULT now(),
            updated_at       timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE platform.tenant_branding (
            tenant_id          uuid PRIMARY KEY REFERENCES platform.tenants (id),
            product_name       text        NOT NULL,
            company_name       text        NOT NULL,
            logo_object_key    text,
            favicon_object_key text,
            theme_json         jsonb       NOT NULL DEFAULT '{}'::jsonb,
            qr_uri_scheme      text        NOT NULL,
            support_url        text,
            updated_at         timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE platform.feature_flags (
            id         uuid PRIMARY KEY,
            tenant_id  uuid,                      -- NULL = global default
            key        text        NOT NULL,
            enabled    boolean     NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    # UNIQUE (tenant_id, key) must treat the NULL tenant as one value (global default per key)
    op.execute(
        "CREATE UNIQUE INDEX feature_flags_scope_key_uq ON platform.feature_flags "
        "(COALESCE(tenant_id, '00000000-0000-0000-0000-000000000000'::uuid), key)"
    )
    create_outbox_table(op, "platform")


def downgrade() -> None:
    drop_outbox_table(op, "platform")
    op.execute("DROP TABLE IF EXISTS platform.feature_flags")
    op.execute("DROP TABLE IF EXISTS platform.tenant_branding")
    op.execute("DROP TABLE IF EXISTS platform.tenants")
