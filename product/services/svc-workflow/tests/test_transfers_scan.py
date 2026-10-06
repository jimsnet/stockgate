"""Scanning on transfers: add scanned stock to a draft, confirm arrival, receive only what was confirmed."""

from __future__ import annotations

import uuid

from .helpers import NUT, Env, ok
from .test_transfers import ITEM, arrived, body, transit

SECOND = "60000000-0000-4000-8000-000000000002"


async def test_scanned_stock_is_added_to_a_draft_and_merged_when_scanned_again(env: Env) -> None:
    transfer = ok(await env.post("/transfers", body(lines=[])), 201)
    scan = {
        "transfer_id": transfer["id"],
        "code": "L-7",
        "stock_item_id": ITEM,
        "sku_id": NUT,
        "quantity": "2",
    }
    first = ok(await env.scan("transfer-add", scan))
    assert (first["action"], first["number"], first["status"]) == ("transfer_add", "TR-000001", "draft")
    ok(await env.scan("transfer-add", scan))
    lines = ok(await env.get(f"/transfers/{transfer['id']}"))["lines"]
    assert [(line["code"], line["stock_item_id"], line["quantity"]) for line in lines] == [
        ("L-7", ITEM, "4.000000")
    ]
    assert (await env.scan("transfer-add", {**scan, "quantity": "0"})).status_code == 422
    assert (await env.scan("transfer-add", {**scan, "code": "bad code"})).status_code == 422


async def test_arrival_is_confirmed_by_scanning_and_only_confirmed_stock_is_received(env: Env) -> None:
    transfer = ok(await env.post("/transfers", body()), 201)
    path = f"/transfers/{transfer['id']}"
    ok(await env.post(f"{path}/ship"), 202)
    shipped = [transit(), transit(transit_id=SECOND, code="P-1-0002")]
    await env.answer("inventory.transfer_shipped", await env.last_request(), transit=shipped)

    missing = await env.scan("transfer-confirm", {"transfer_id": transfer["id"], "code": "L-NOPE"})
    assert (missing.status_code, missing.json()["code"]) == (404, "NOT_IN_TRANSIT")
    assert (await env.post(f"{path}/receive", {"only_confirmed": True})).json()["code"] == "NOTHING_CONFIRMED"
    confirmed = ok(await env.scan("transfer-confirm", {"transfer_id": transfer["id"], "code": "P-1"}))
    assert confirmed["detail"] == {"confirmed": 1, "unconfirmed": 1}

    ok(await env.post(f"{path}/receive", {"only_confirmed": True}), 202)
    tx = await env.last_request()
    assert tx["lines"] == [{"transit_id": SECOND, "re_qc": False}]
    await env.answer("inventory.transfer_received", tx, transit=[arrived(transit_id=SECOND)])
    partly = ok(await env.get(path))
    assert partly["status"] == "in_transit" and partly["received_at"] is None
    assert {t["id"]: t["status"] for t in partly["transit"]} == {
        SECOND: "received",
        transit()["id"]: "in_transit",
    }
    assert next(t for t in partly["transit"] if t["id"] == SECOND)["confirmed_by"] == "operator-1"

    ok(await env.post(f"{path}/receive"), 202)
    tx = await env.last_request()
    assert tx["lines"] == [{"transit_id": transit()["id"], "re_qc": False}]
    await env.answer("inventory.transfer_received", tx, transit=[arrived()])
    done = ok(await env.get(path))
    assert done["status"] == "received" and done["received_at"]


async def test_a_scan_replayed_with_its_key_acts_once_and_a_reused_key_is_refused(env: Env) -> None:
    transfer = ok(await env.post("/transfers", body(lines=[])), 201)
    scan = {
        "transfer_id": transfer["id"],
        "code": "L-7",
        "stock_item_id": ITEM,
        "sku_id": NUT,
        "quantity": "2",
    }
    key = f"device-1:{uuid.uuid4()}"
    first = await env.scan("transfer-add", scan, key)
    again = await env.scan("transfer-add", scan, key)
    assert again.status_code == 200 and again.headers["Idempotent-Replayed"] == "true"
    assert again.json() == first.json()
    assert ok(await env.get(f"/transfers/{transfer['id']}"))["lines"][0]["quantity"] == "2.000000"
    reused = await env.scan("transfer-add", {**scan, "quantity": "3"}, key)
    assert (reused.status_code, reused.json()["code"]) == (409, "IDEMPOTENCY_KEY_REUSED")
    assert (await env.scan("transfer-add", scan, "short")).status_code == 422
    log = ok(await env.get("/scan/log", document_type="transfer", document_id=transfer["id"]))
    assert [(e["action"], e["code"], e["actor"]) for e in log] == [("transfer_add", "L-7", "operator-1")]
