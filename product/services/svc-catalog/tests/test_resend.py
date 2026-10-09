"""Resending the catalog: every record announced again, parents first, for administrators only."""

from __future__ import annotations

from helpers import Env


async def test_resend_announces_every_record_again(env: Env) -> None:
    wh = (await env.post("/facilities", {"code": "WH-01", "name": "Main", "type": "warehouse"})).json()
    await env.post("/facilities", {"code": "A", "name": "Zone A", "type": "zone", "parent_id": wh["id"]})
    sku = await env.post(
        "/skus", {"sku_code": "BOLT", "name": "Bolt", "base_uom_code": "EA", "tracking_mode": "lot_quantity"}
    )
    assert sku.status_code == 201, sku.text
    before = await env.scalar("SELECT count(*) FROM catalog.outbox")

    response = await env.post("/admin/resend", {})
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["counts"]["facility"] == 2 and body["counts"]["sku"] == 1
    assert body["counts"]["uom"] > 0 and body["counts"]["store"] >= 1
    assert body["total"] == sum(body["counts"].values())
    assert await env.scalar("SELECT count(*) FROM catalog.outbox") == before + body["total"]

    resent = await env.rows(
        "SELECT event_type, payload FROM catalog.outbox "
        "WHERE event_type LIKE '%\\_updated' ORDER BY occurred_at"
    )
    kinds = [r["event_type"] for r in resent]
    assert kinds.index("catalog.uom_updated") < kinds.index("catalog.sku_updated")
    paths = [r["payload"]["payload"]["path"] for r in resent if r["event_type"] == "catalog.facility_updated"]
    assert paths == ["WH-01", "WH-01.A"]
    sku_event = next(r for r in resent if r["event_type"] == "catalog.sku_updated")
    assert sku_event["payload"]["payload"]["base_uom_code"] == "EA"


async def test_only_administrators_resend(env: Env) -> None:
    response = await env.post("/admin/resend", {}, env.auth(["supervisor"]))
    assert response.status_code == 403
