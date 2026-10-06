"""Transfer routes and transfers: route matching, approvals, ship (transfer_out) and receive (transfer_in)."""

from __future__ import annotations

import uuid
from typing import Any

from .helpers import ARCHIVE, BOLT, MAIN, NUT, PROD, WH1, WH1_A, WH2, Env, movement, ok

ITEM = str(uuid.uuid4())
TRANSIT = "60000000-0000-4000-8000-000000000001"


def transit(
    sku_id: str = NUT, qc_status: str = "passed", transit_id: str = TRANSIT, code: str = "L-20261006-001"
) -> dict[str, Any]:
    return {
        "id": transit_id,
        "stock_item_id": ITEM,
        "code": code,
        "sku_id": sku_id,
        "qc_status": qc_status,
        "quantity": "5.000000",
        "from_facility_id": WH1,
        "from_store_id": MAIN,
        "to_facility_id": WH1,
        "to_store_id": PROD,
        "status": "in_transit",
        "expiry_date": None,
    }


def arrived(sku_id: str = NUT, transit_id: str = TRANSIT) -> dict[str, Any]:
    return {**transit(sku_id, transit_id=transit_id), "status": "received"}


def body(src_store: str = MAIN, dst_store: str = PROD, sku_id: str = NUT, **extra: Any) -> dict[str, Any]:
    return {
        "from_facility_id": extra.pop("from_facility_id", WH1),
        "from_store_id": src_store,
        "to_facility_id": extra.pop("to_facility_id", WH1),
        "to_store_id": dst_store,
        "lines": [{"sku_id": sku_id, "quantity": "5"}],
        **extra,
    }


async def test_templates_are_created_once_per_tenant(env: Env) -> None:
    routes = ok(await env.get("/transfer-routes"))
    again = ok(await env.get("/transfer-routes"))
    assert [r["code"] for r in routes] == [r["code"] for r in again]
    assert {r["code"] for r in routes} == {
        "FROM-ARCHIVE", "PRODUCTION-FLOOR", "STORE-TO-PRODUCTION", "STORE-TO-STORE", "TO-ARCHIVE"
    }  # fmt: skip


async def test_custody_transfer_ships_and_is_received(env: Env) -> None:
    transfer = ok(await env.post("/transfers", body()), 201)
    assert (transfer["number"], transfer["kind"], transfer["route_code"]) == (
        "TR-000001",
        "custody",
        "STORE-TO-PRODUCTION",
    )
    assert (await env.post(f"/transfers/{transfer['id']}/approve", headers=env.supervisor)).json()[
        "code"
    ] == ("APPROVAL_NOT_REQUIRED")
    assert ok(await env.post(f"/transfers/{transfer['id']}/ship"), 202)["status"] == "shipping"
    tx = await env.last_request()
    assert tx["kind"] == "transfer_out" and tx["document_type"] == "transfer"
    assert tx["lines"] == [
        {"facility_id": WH1, "store_id": MAIN, "to_facility_id": WH1, "to_store_id": PROD, "sku_id": NUT,
         "qc_status": "passed", "quantity": "5.000000"}
    ]  # fmt: skip
    await env.answer("inventory.transfer_shipped", tx, transit=[transit()])
    shipped = ok(await env.get(f"/transfers/{transfer['id']}"))
    assert shipped["status"] == "in_transit" and shipped["transit"][0]["id"] == TRANSIT
    assert (await env.post(f"/transfers/{transfer['id']}/cancel")).json()["code"] == "INVALID_STATUS"

    ok(await env.post(f"/transfers/{transfer['id']}/receive"), 202)
    tx = await env.last_request()
    assert (tx["kind"], tx["lines"]) == ("transfer_in", [{"transit_id": TRANSIT, "re_qc": False}])
    await env.reject(tx, "TRANSIT_CLOSED")
    assert ok(await env.get(f"/transfers/{transfer['id']}"))["status"] == "in_transit"
    ok(await env.post(f"/transfers/{transfer['id']}/receive"), 202)
    await env.answer("inventory.transfer_received", await env.last_request(), transit=[arrived()])
    received = ok(await env.get(f"/transfers/{transfer['id']}"))
    assert (received["status"], received["transit"][0]["status"]) == ("received", "received")
    assert received["inspection_id"] is None


async def test_re_qc_route_opens_an_inspection_on_receipt(env: Env) -> None:
    route = ok(await env.get("/transfer-routes"))
    store_to_production = next(r for r in route if r["code"] == "STORE-TO-PRODUCTION")
    fields = {
        k: v
        for k, v in store_to_production.items()
        if k not in {"id", "version", "created_by", "updated_by", "created_at", "updated_at"}
    }
    assert (
        await env.put(f"/transfer-routes/{store_to_production['id']}", {**fields, "re_qc": True})
    ).status_code == 403
    ok(await env.put(f"/transfer-routes/{store_to_production['id']}", {**fields, "re_qc": True}, env.admin))
    transfer = ok(await env.post("/transfers", body(sku_id=BOLT)), 201)
    assert transfer["re_qc"] is True
    ok(await env.post(f"/transfers/{transfer['id']}/ship"), 202)
    await env.answer("inventory.transfer_shipped", await env.last_request(), transit=[transit(BOLT)])
    ok(await env.post(f"/transfers/{transfer['id']}/receive"), 202)
    tx = await env.last_request()
    assert tx["lines"] == [{"transit_id": TRANSIT, "re_qc": True}]
    await env.answer(
        "inventory.transfer_received",
        tx,
        movements=[movement(ITEM, BOLT, "5", "pending", store=PROD)],
        transit=[arrived(BOLT)],
    )
    received = ok(await env.get(f"/transfers/{transfer['id']}"))
    inspection = ok(await env.get(f"/inspections/{received['inspection_id']}"))
    assert (inspection["source_type"], inspection["source_number"]) == ("transfer", "TR-000001")


async def test_moving_out_of_the_archive_needs_a_reason_a_supervisor_and_approval(env: Env) -> None:
    out_of_archive = body(ARCHIVE, MAIN)
    assert (await env.post("/transfers", out_of_archive, env.supervisor)).json()["code"] == "REASON_REQUIRED"
    with_reason = {**out_of_archive, "reason": "Back into use"}
    assert (await env.post("/transfers", with_reason)).status_code == 403
    transfer = ok(await env.post("/transfers", with_reason, env.supervisor), 201)
    assert (transfer["route_code"], transfer["requires_approval_role"]) == ("FROM-ARCHIVE", "supervisor")
    ok(await env.post("/transfers", body()), 201)  # no approval needed
    waiting = ok(await env.get("/transfers", awaiting_approval="true"))
    assert [t["number"] for t in waiting["items"]] == [transfer["number"]]
    assert (await env.post(f"/transfers/{transfer['id']}/ship")).json()["code"] == "APPROVAL_REQUIRED"
    assert (await env.post(f"/transfers/{transfer['id']}/approve")).status_code == 403
    own = await env.post(f"/transfers/{transfer['id']}/approve", headers=env.supervisor)
    assert (own.status_code, own.json()["code"]) == (403, "SELF_APPROVAL")
    other = env.auth(["supervisor"], sub="supervisor-2")
    approved = ok(await env.post(f"/transfers/{transfer['id']}/approve", headers=other))
    assert (approved["status"], approved["approved_by"]) == ("approved", "supervisor-2")
    assert ok(await env.get("/transfers", awaiting_approval="true"))["total"] == 0
    ok(await env.post(f"/transfers/{transfer['id']}/ship"), 202)
    tx = await env.last_request()
    assert tx["reason"] == "Back into use"
    await env.reject(tx, "INSUFFICIENT_STOCK")
    assert ok(await env.get(f"/transfers/{transfer['id']}"))["status"] == "approved"


async def test_route_matching(env: Env) -> None:
    assert (await env.post("/transfers", body(PROD, MAIN))).json()["code"] == "NO_TRANSFER_ROUTE"
    into_archive = ok(await env.post("/transfers", body(MAIN, ARCHIVE)), 201)
    assert into_archive["route_code"] == "TO-ARCHIVE"
    relocation = ok(await env.post("/transfers", body(MAIN, MAIN, to_facility_id=WH2)), 201)
    assert (relocation["kind"], relocation["route_code"]) == ("relocation", "STORE-TO-STORE")
    both = ok(await env.post("/transfers", body(MAIN, PROD, to_facility_id=WH1_A)), 201)
    assert both["kind"] == "relocation_custody"

    async def numbers(*facilities: str) -> set[str]:
        page = ok(await env.get("/transfers", facility_id=list(facilities)))
        return {t["number"] for t in page["items"]}

    assert await numbers(WH2) == {relocation["number"]}
    assert await numbers(WH1_A) == {both["number"]}
    assert await numbers(WH2, WH1_A) == {relocation["number"], both["number"]}
    assert await numbers(WH1) == {into_archive["number"], relocation["number"], both["number"]}
    assert (await env.post("/transfers", body(MAIN, MAIN))).status_code == 422
    special = {
        "code": "wh1-prod-back", "name": "Production back to stock in WH-01", "src_store_kind": "production_store",
        "dst_store_kind": "storehouse", "dst_facility_id": WH1, "requires_approval_role": "tenant_admin",
    }  # fmt: skip
    route = ok(await env.post("/transfer-routes", special, env.admin), 201)
    assert route["code"] == "WH1-PROD-BACK"
    assert (await env.post("/transfer-routes", special, env.admin)).json()["code"] == "DUPLICATE_CODE"
    back = ok(await env.post("/transfers", body(PROD, MAIN, to_facility_id=WH1_A)), 201)
    assert back["requires_approval_role"] == "tenant_admin"
    assert (await env.post(f"/transfers/{back['id']}/approve", headers=env.supervisor)).status_code == 403
    assert ok(await env.post(f"/transfers/{back['id']}/approve", headers=env.admin))["status"] == "approved"
    outside = env.auth(["operator"], scopes=["WH-02"])
    assert ok(await env.get("/transfers", outside))["total"] == 1  # the relocation into WH-02
    assert (await env.get(f"/transfers/{relocation['id']}", outside)).status_code == 200
    assert (await env.post(f"/transfers/{relocation['id']}/ship", headers=outside)).status_code == 403
