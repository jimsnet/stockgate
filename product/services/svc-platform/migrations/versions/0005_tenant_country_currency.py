"""tenant country (picks the tax regime) and base currency (the books' currency)

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-09
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE platform.tenants
            ADD COLUMN country text NOT NULL DEFAULT 'IN' CHECK (country ~ '^[A-Z]{2}$'),
            ADD COLUMN base_currency text NOT NULL DEFAULT 'INR' CHECK (base_currency ~ '^[A-Z]{3}$')
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE platform.tenants DROP COLUMN base_currency, DROP COLUMN country")
