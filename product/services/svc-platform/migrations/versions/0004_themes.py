"""saved themes per tenant and the organisation's default theme

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-06
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE platform.themes (
            tenant_id  uuid        NOT NULL REFERENCES platform.tenants (id),
            id         uuid        NOT NULL,
            name       text        NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 60),
            theme_json jsonb       NOT NULL,
            version    integer     NOT NULL DEFAULT 1 CHECK (version >= 1),
            created_by text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_by text,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id)
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX themes_name_uq ON platform.themes (tenant_id, lower(btrim(name)))")
    # A preset key ('light', 'dark', 'contrast') or the id of a saved theme. theme_json keeps a copy of its
    # tokens so the public bootstrap (sign-in page) needs no extra lookup.
    op.execute(
        "ALTER TABLE platform.tenant_branding ADD COLUMN default_theme_id text NOT NULL DEFAULT 'light'"
    )
    # Existing tenants keep what they had: their current theme becomes a saved theme and the default.
    op.execute(
        """
        INSERT INTO platform.themes (tenant_id, id, name, theme_json, created_by, updated_by)
        SELECT tenant_id, gen_random_uuid(), 'Organisation theme', theme_json, 'migration', 'migration'
        FROM platform.tenant_branding
        """
    )
    op.execute(
        """
        UPDATE platform.tenant_branding b SET default_theme_id = t.id::text
        FROM platform.themes t WHERE t.tenant_id = b.tenant_id
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE platform.tenant_branding DROP COLUMN default_theme_id")
    op.execute("DROP TABLE platform.themes")
