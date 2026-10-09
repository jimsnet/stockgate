"""Two-step transfers: ship into transit, receive at the destination, re-QC, guards."""

from __future__ import annotations

import uuid
from typing import Any

from .helpers import ARCHIVE, BOLT, MAIN, NUT, PROD, WH1, WH2, Env, sku

DOC = {"document_type": "transfer", "document_id": str(uuid.uuid4())}


def out_line(sku_id: str, quantity: str, **extra: Any) -> dict[str, Any]:
    return {
        "sku_id": sku_id,
        "facility_id": WH1,
        "store_id": MAIN,
        "to_facility_id": WH2,
        "to_store_id": MAIN,
        "quantity": quantity,
        **extra,
    }


async def test_ship_by_sku_takes_earliest_expiry_and_stock_is_on_hand_nowhere_until_received(
    env: Env,
) -> None:
    await env.receive(NUT, "5", lot_code="LATE", expiry_date="2031-01-01")
    await env.receive(NUT, "5", lot_code="EARLY", expiry_date="2030-01-01")
    shipped = await env.ok("transfer_out", [out_line(NUT, "7")], **DOC)
    assert [(t["code"], t["quantity"]) for t in shipped["transit"]] == [
        ("EARLY", "5.000000"),
        ("LATE", "2.000000"),
    ]
    assert {m["ledger_kind"] for m in shipped["movements"]} == {"transfer_out"}
    source = await env.balance(NUT)
    assert source is not None and source["on_hand"] == "3.000000"
    assert await env.balance(NUT, facility=WH2) is None
    listed = (await env.get("/transit", document_id=DOC["document_id"])).json()
    assert listed["total"] == 2 and listed["items"][0]["to_facility_code"] == "WH-02"

    lines = [{"transit_id": t["id"]} for t in shipped["transit"]]
    received = await env.ok("transfer_in", lines, **DOC)
    assert {m["to_status"] for m in received["movements"]} == {"passed"}
    target = await env.balance(NUT, facility=WH2)
    assert target is not None and target["available"] == "7.000000"
    assert (await env.get("/transit", document_id=DOC["document_id"])).json()["total"] == 0
    again = await env.tx("transfer_in", lines, **DOC)
    assert again.json()["code"] == "TRANSIT_CLOSED"
    events = [
        r["event_type"]
        for r in await env.rows(
            "SELECT event_type FROM inventory.outbox "
            "WHERE event_type <> 'inventory.position_changed' ORDER BY occurred_at"
        )
    ]
    assert events[-2:] == ["inventory.transfer_shipped", "inventory.transfer_received"]

    # each posting announces the positions it touched: stock held there and transit on its way to it
    positions = [
        (p["key"], p["payload"]["stock_items"], p["payload"]["in_transit"])
        for p in await env.rows(
            "SELECT key, payload -> 'payload' AS payload FROM inventory.outbox "
            "WHERE event_type = 'inventory.position_changed' ORDER BY occurred_at"
        )
    ]
    shipping, receiving = positions[-3:-1], positions[-1]
    assert sorted(shipping) == sorted([(f"{WH1}:{MAIN}", 1, 0), (f"{WH2}:{MAIN}", 0, 2)])
    assert receiving == (f"{WH2}:{MAIN}", 2, 0)


async def test_re_qc_applies_only_to_skus_that_ask_for_it(env: Env) -> None:
    await env.event(
        "catalog.sku_updated",
        {**sku(NUT, "NUT", "lot_quantity", requires_qc=False, version=2), "re_qc_on_transfer": True},
    )
    await env.receive(NUT, "4")
    [lot] = (await env.receive(BOLT, "4"))["stock_items"]
    await env.ok(
        "qc", [{"stock_item_id": lot["id"], "facility_id": WH1, "store_id": MAIN, "decision": "pass"}]
    )
    shipped = await env.ok("transfer_out", [out_line(NUT, "4"), out_line(BOLT, "4")], **DOC)
    received = await env.ok(
        "transfer_in", [{"transit_id": t["id"], "re_qc": True} for t in shipped["transit"]], **DOC
    )
    statuses = {m["code"]: m["to_status"] for m in received["movements"]}
    nut_code = next(t["code"] for t in shipped["transit"] if t["sku_id"] == NUT)
    assert statuses == {nut_code: "pending", lot["code"]: "passed"}


async def test_custody_transfer_into_archive_leaves_available_and_reserved_stock_stays(env: Env) -> None:
    [lot] = (await env.receive(NUT, "10"))["stock_items"]
    await env.ok(
        "reserve",
        [{"stock_item_id": lot["id"], "facility_id": WH1, "store_id": MAIN, "quantity": "6"}],
        document_type="stock_issue",
        document_id=str(uuid.uuid4()),
    )
    too_much = await env.tx(
        "transfer_out", [out_line(NUT, "5", to_facility_id=WH1, to_store_id=ARCHIVE)], **DOC
    )
    assert too_much.status_code == 409 and too_much.json()["code"] == "INSUFFICIENT_STOCK"
    shipped = await env.ok(
        "transfer_out", [out_line(NUT, "4", to_facility_id=WH1, to_store_id=ARCHIVE)], **DOC
    )
    await env.ok("transfer_in", [{"transit_id": shipped["transit"][0]["id"]}], **DOC)
    archive = await env.balance(NUT, store=ARCHIVE)
    assert archive is not None and (archive["on_hand"], archive["available"]) == ("4.000000", "0.000000")


async def test_guards(env: Env) -> None:
    [lot] = (await env.receive(NUT, "2"))["stock_items"]
    same = await env.tx("transfer_out", [out_line(NUT, "1", to_facility_id=WH1)], **DOC)
    assert same.status_code == 422
    no_document = await env.tx("transfer_out", [out_line(NUT, "1")])
    assert no_document.status_code == 422
    explicit = {**out_line(NUT, "1", to_store_id=PROD), "sku_id": None, "stock_item_id": lot["id"]}
    shipped = await env.ok("transfer_out", [explicit], **DOC)
    other = {"document_type": "transfer", "document_id": str(uuid.uuid4())}
    mismatch = await env.tx("transfer_in", [{"transit_id": shipped["transit"][0]["id"]}], **other)
    assert mismatch.json()["code"] == "TRANSIT_MISMATCH"
    operator = await env.tx("transfer_out", [out_line(NUT, "1")], env.supervisor, **DOC)
    assert operator.status_code == 403
