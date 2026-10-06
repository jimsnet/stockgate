"""suppliers with their QR profile (P2-Q03a)

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-06

``qr_profile`` tells how to read the code a supplier prints on its packs (ADR-012): ``opaque`` (the
whole text is the code), ``url_template``, ``gs1`` or ``regex``. It is validated by the API.
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE catalog.suppliers (
            id           uuid PRIMARY KEY,
            tenant_id    uuid NOT NULL,
            code         text NOT NULL CHECK (code = upper(code) AND code ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$'),
            name         text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
            contact_name text CHECK (length(contact_name) <= 100),
            email        text CHECK (length(email) <= 200),
            phone        text CHECK (length(phone) <= 40),
            notes        text CHECK (length(notes) <= 2000),
            qr_profile   jsonb NOT NULL DEFAULT '{"parser": "opaque"}'::jsonb
                         CHECK (qr_profile ->> 'parser' IN ('opaque', 'url_template', 'gs1', 'regex')),
            status       text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive')),
            version      integer     NOT NULL DEFAULT 1,
            created_at   timestamptz NOT NULL DEFAULT now(),
            updated_at   timestamptz NOT NULL DEFAULT now(),
            created_by   text,
            updated_by   text,
            UNIQUE (tenant_id, id),
            UNIQUE (tenant_id, code)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS catalog.suppliers")
