"""Per-tenant defaults, created the first time a tenant uses the catalog.

A tenant that has never configured anything must still be able to receive stock, so each tenant gets:

* a vocabulary of store kinds (editable),
* one default store ``MAIN`` (so single-owner deployments never have to think about stores), and
* a handful of common units of measure.

Creation is idempotent and race-safe: whoever wins the ``tenant_defaults`` insert seeds the rest in the
same transaction; concurrent requests wait on that unique key and then see committed data. The created
records are announced like any other change, so other services can build their local copies.
"""

from __future__ import annotations

from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .events import emit
from .models import StoreKindOut, StoreOut, UomOut

SYSTEM = "system"

# code, name, allocatable by default
STORE_KINDS: tuple[tuple[str, str, bool], ...] = (
    ("storehouse", "Storehouse", True),
    ("production_store", "Production store", True),
    ("production_floor", "Production floor", True),
    ("stockyard", "Stockyard", True),
    ("archive", "Archive", False),
)

# code, name, decimal places
UOMS: tuple[tuple[str, str, int], ...] = (
    ("EA", "Each", 0),
    ("BOX", "Box", 0),
    ("PACK", "Pack", 0),
    ("SET", "Set", 0),
    ("ROLL", "Roll", 0),
    ("KG", "Kilogram", 3),
    ("G", "Gram", 0),
    ("L", "Litre", 3),
    ("ML", "Millilitre", 0),
    ("M", "Metre", 2),
)

DEFAULT_STORE_CODE = "MAIN"
DEFAULT_STORE_NAME = "Main store"
DEFAULT_STORE_KIND = "storehouse"


async def ensure_defaults(session: AsyncSession, tenant_id: UUID) -> bool:
    """Create the tenant's defaults if missing. Returns True when this call created them."""
    inserted = await session.execute(
        text(
            "INSERT INTO catalog.tenant_defaults (tenant_id) VALUES (:t) "
            "ON CONFLICT DO NOTHING RETURNING tenant_id"
        ),
        {"t": tenant_id},
    )
    if inserted.first() is None:
        return False

    for code, name, allocatable in STORE_KINDS:
        row = (
            (
                await session.execute(
                    text(
                        "INSERT INTO catalog.store_kinds "
                        "(id, tenant_id, code, name, default_allocatable, created_by, updated_by) "
                        "VALUES (:id, :t, :code, :name, :alloc, :by, :by) RETURNING *"
                    ),
                    {
                        "id": uuid4(),
                        "t": tenant_id,
                        "code": code,
                        "name": name,
                        "alloc": allocatable,
                        "by": SYSTEM,
                    },
                )
            )
            .mappings()
            .one()
        )
        await emit(
            session,
            tenant_id=tenant_id,
            actor=SYSTEM,
            aggregate="store_kind",
            verb="created",
            snapshot=StoreKindOut.model_validate(dict(row)),
        )
    for code, name, places in UOMS:
        row = (
            (
                await session.execute(
                    text(
                        "INSERT INTO catalog.uoms "
                        "(id, tenant_id, code, name, decimal_places, created_by, updated_by) "
                        "VALUES (:id, :t, :code, :name, :places, :by, :by) RETURNING *"
                    ),
                    {
                        "id": uuid4(),
                        "t": tenant_id,
                        "code": code,
                        "name": name,
                        "places": places,
                        "by": SYSTEM,
                    },
                )
            )
            .mappings()
            .one()
        )
        await emit(
            session,
            tenant_id=tenant_id,
            actor=SYSTEM,
            aggregate="uom",
            verb="created",
            snapshot=UomOut.model_validate(dict(row)),
        )
    row = (
        (
            await session.execute(
                text(
                    "INSERT INTO catalog.stores "
                    "(id, tenant_id, code, name, kind_code, is_default, created_by, updated_by) "
                    "VALUES (:id, :t, :code, :name, :kind, true, :by, :by) RETURNING *"
                ),
                {
                    "id": uuid4(),
                    "t": tenant_id,
                    "code": DEFAULT_STORE_CODE,
                    "name": DEFAULT_STORE_NAME,
                    "kind": DEFAULT_STORE_KIND,
                    "by": SYSTEM,
                },
            )
        )
        .mappings()
        .one()
    )
    await emit(
        session,
        tenant_id=tenant_id,
        actor=SYSTEM,
        aggregate="store",
        verb="created",
        snapshot=StoreOut.model_validate(dict(row)),
    )
    return True
