"""people: the names of the users who act in workflow

Revision ID: 0011
Revises: 0010
Create Date: 2026-10-08

Documents keep the acting user's id (the token subject). Users live in the identity provider, so the name
from the token is kept here whenever someone decides something, for the insight pages. Earlier actors have
no row until they act again.
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE workflow.people (
            tenant_id  uuid        NOT NULL,
            user_id    text        NOT NULL,
            name       text        NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, user_id)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS workflow.people")
