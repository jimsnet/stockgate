"""position occupancy: announce every position that already holds stock

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-10

From now on every posting publishes ``inventory.position_changed`` for the positions it touched, so catalog
can refuse to deactivate a facility or store that still holds stock. Stock that was there before has never
been announced: this puts one event per occupied position (held, or on its way there) in the outbox.
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        WITH held AS (
            SELECT tenant_id, facility_id, store_id, count(*) AS stock_items
            FROM inventory.holdings WHERE quantity > 0
            GROUP BY tenant_id, facility_id, store_id
        ), coming AS (
            SELECT tenant_id, to_facility_id AS facility_id, to_store_id AS store_id, count(*) AS in_transit
            FROM inventory.transit WHERE status = 'in_transit'
            GROUP BY tenant_id, to_facility_id, to_store_id
        ), positions AS (
            SELECT tenant_id, facility_id, store_id,
                   COALESCE(h.stock_items, 0) AS stock_items, COALESCE(c.in_transit, 0) AS in_transit
            FROM held h FULL JOIN coming c USING (tenant_id, facility_id, store_id)
        ), numbered AS (
            SELECT gen_random_uuid() AS id, * FROM positions
        )
        INSERT INTO inventory.outbox
            (id, tenant_id, topic, key, event_type, aggregate_type, aggregate_id, payload, occurred_at)
        SELECT p.id, p.tenant_id, 'wms.inventory.events', p.facility_id || ':' || p.store_id,
               'inventory.position_changed', 'position', p.facility_id || ':' || p.store_id,
               jsonb_build_object(
                   'event_id', p.id, 'event_type', 'inventory.position_changed', 'occurred_at', now(),
                   'tenant_id', p.tenant_id, 'actor', 'inventory', 'schema_version', 1,
                   'payload', jsonb_build_object(
                       'facility_id', p.facility_id, 'store_id', p.store_id,
                       'stock_items', p.stock_items, 'in_transit', p.in_transit, 'as_of', now()
                   )
               ),
               now()
        FROM numbered p
        """
    )


def downgrade() -> None:
    pass
