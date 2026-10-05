"""tenant hosts (public host name -> tenant), used by the public bootstrap endpoint

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-06
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE platform.tenant_hosts (
            host       public.citext PRIMARY KEY,
            tenant_id  uuid        NOT NULL REFERENCES platform.tenants (id),
            created_at timestamptz NOT NULL DEFAULT now(),
            CHECK (host::text ~ '^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$')
        )
        """
    )
    op.execute("CREATE INDEX tenant_hosts_tenant_idx ON platform.tenant_hosts (tenant_id)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS platform.tenant_hosts")
