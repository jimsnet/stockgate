"""recipes: what a semi-finished or finished product is made of, and issues raised from them

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-07

A recipe makes ``output_quantity`` of a product from its lines; each line names a material, the quantity
that goes into the product and the quantity expected to be wasted. Only active recipes are used, and a
product has at most one active recipe. An issue raised for a product keeps the recipe and the quantity to
make; each of its lines keeps the part of its quantity that is wastage.
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"


def upgrade() -> None:
    op.execute("ALTER TABLE workflow.skus ADD COLUMN item_type text NOT NULL DEFAULT 'raw_material'")
    op.execute(
        f"""
        CREATE TABLE workflow.recipes (
            tenant_id       uuid        NOT NULL,
            id              uuid        NOT NULL,
            code            text        NOT NULL,
            name            text        NOT NULL,
            output_sku_id   uuid        NOT NULL,
            output_quantity {_QTY}      NOT NULL CHECK (output_quantity > 0),
            notes           text,
            status          text        NOT NULL CHECK (status IN ('active', 'inactive')),
            version         integer     NOT NULL DEFAULT 1,
            created_by      text        NOT NULL,
            updated_by      text        NOT NULL,
            created_at      timestamptz NOT NULL DEFAULT now(),
            updated_at      timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, code)
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX recipes_one_active ON workflow.recipes (tenant_id, output_sku_id) "
        "WHERE status = 'active'"
    )
    op.execute(
        f"""
        CREATE TABLE workflow.recipe_lines (
            tenant_id        uuid    NOT NULL,
            recipe_id        uuid    NOT NULL,
            line_no          integer NOT NULL,
            sku_id           uuid    NOT NULL,
            quantity         {_QTY}  NOT NULL CHECK (quantity > 0),
            wastage_quantity {_QTY}  NOT NULL DEFAULT 0 CHECK (wastage_quantity >= 0),
            PRIMARY KEY (tenant_id, recipe_id, line_no),
            UNIQUE (tenant_id, recipe_id, sku_id),
            FOREIGN KEY (tenant_id, recipe_id) REFERENCES workflow.recipes (tenant_id, id) ON DELETE CASCADE
        )
        """
    )
    op.execute(
        f"ALTER TABLE workflow.issues ADD COLUMN recipe_id uuid, ADD COLUMN produce_sku_id uuid, "
        f"ADD COLUMN produce_quantity {_QTY}"
    )
    op.execute(
        f"ALTER TABLE workflow.issue_lines ADD COLUMN wastage_quantity {_QTY} NOT NULL DEFAULT 0 "
        "CHECK (wastage_quantity >= 0 AND wastage_quantity <= quantity)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE workflow.issue_lines DROP COLUMN IF EXISTS wastage_quantity")
    op.execute(
        "ALTER TABLE workflow.issues DROP COLUMN IF EXISTS recipe_id, DROP COLUMN IF EXISTS produce_sku_id, "
        "DROP COLUMN IF EXISTS produce_quantity"
    )
    op.execute("DROP TABLE IF EXISTS workflow.recipe_lines")
    op.execute("DROP TABLE IF EXISTS workflow.recipes")
    op.execute("ALTER TABLE workflow.skus DROP COLUMN IF EXISTS item_type")
