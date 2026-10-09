"""people: the names of the users who act in commerce

Revision ID: 0010
Revises: 0009
Create Date: 2026-10-10

Documents keep the acting user's id (the token subject). Users live in the identity provider, so the name
from the token is kept here whenever someone changes something, and screens show it instead of the id.
Earlier actors have no row until they act again.
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE commerce.people (
            tenant_id  uuid        NOT NULL,
            user_id    text        NOT NULL,
            name       text        NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, user_id)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS commerce.people")
