"""A facility or store that holds stock (per inventory's announcements) cannot be deactivated."""

from __future__ import annotations

from typing import Any

from helpers import Env
from sqlalchemy import text

CHANGED = "inventory.position_changed"


async def make(env: Env, path: str, body: dict[str, Any]) -> dict[str, Any]:
    response = await env.post(path, body)
    assert response.status_code == 201, response.text
    return dict(response.json())


def position(facility: str, store: str, items: int, transit: int, at: str) -> dict[str, Any]:
    return {
        "facility_id": facility,
        "store_id": store,
        "stock_items": items,
        "in_transit": transit,
        "as_of": at,
    }


async def test_facilities_and_stores_holding_stock_stay_active(env: Env) -> None:
    wh = await make(env, "/facilities", {"code": "WH-01", "name": "Main", "type": "warehouse"})
    bin_ = await make(env, "/facilities", {"code": "B1", "name": "Bin", "type": "bin", "parent_id": wh["id"]})
    store = await make(env, "/stores", {"code": "PROD", "name": "Production", "kind_code": "storehouse"})

    await env.event(CHANGED, position(bin_["id"], store["id"], 3, 0, "2026-10-10T10:00:00+00:00"))

    response = await env.patch(f"/facilities/{bin_['id']}", {"status": "inactive"})
    assert response.status_code == 409
    assert response.json()["code"] == "FACILITY_HOLDS_STOCK"
    assert response.json()["extras"] == {"stock_items": 3, "in_transit": 0}
    response = await env.patch(f"/stores/{store['id']}", {"status": "inactive"})
    assert response.json()["code"] == "STORE_HOLDS_STOCK"

    # an older announcement arriving late does not undo a newer one
    await env.event(CHANGED, position(bin_["id"], store["id"], 0, 1, "2026-10-10T11:00:00+00:00"))
    await env.event(CHANGED, position(bin_["id"], store["id"], 0, 0, "2026-10-10T09:00:00+00:00"))
    response = await env.patch(f"/facilities/{bin_['id']}", {"status": "inactive"})
    assert response.json()["code"] == "FACILITY_HOLDS_STOCK"
    assert response.json()["extras"]["in_transit"] == 1

    await env.event(CHANGED, position(bin_["id"], store["id"], 0, 0, "2026-10-10T12:00:00+00:00"))
    assert (await env.patch(f"/facilities/{bin_['id']}", {"status": "inactive"})).status_code == 200
    assert (await env.patch(f"/stores/{store['id']}", {"status": "inactive"})).status_code == 200


async def test_stock_anywhere_inside_blocks_the_parent(env: Env) -> None:
    wh = await make(env, "/facilities", {"code": "WH-01", "name": "Main", "type": "warehouse"})
    zone = await make(
        env, "/facilities", {"code": "Z", "name": "Zone", "type": "zone", "parent_id": wh["id"]}
    )
    other = await make(env, "/facilities", {"code": "WH-010", "name": "Look-alike", "type": "warehouse"})
    store = (await env.get("/stores")).json()["items"][0]

    # the zone is inactive already (deactivated before stock was checked), yet holds stock
    await env.event(CHANGED, position(zone["id"], store["id"], 2, 0, "2026-10-10T10:00:00+00:00"))
    async with env.db.session() as session:
        await session.execute(
            text("UPDATE catalog.facilities SET status = 'inactive' WHERE id = :i"), {"i": zone["id"]}
        )
    response = await env.patch(f"/facilities/{wh['id']}", {"status": "inactive"})
    assert response.json()["code"] == "FACILITY_HOLDS_STOCK"
    assert (await env.patch(f"/facilities/{other['id']}", {"status": "inactive"})).status_code == 200
