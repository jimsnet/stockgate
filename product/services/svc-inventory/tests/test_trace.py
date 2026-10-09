"""Traceability: document numbers on stock, production output, and the chain in both directions."""

from __future__ import annotations

import uuid
from typing import Any

from .helpers import BOLT, FLOUR, MAIN, NUT, WH1, Env


def doc(document_type: str, number: str, document_id: str | None = None) -> dict[str, str]:
    return {
        "document_type": document_type,
        "document_id": document_id or str(uuid.uuid4()),
        "document_number": number,
    }


def at(item_id: str, quantity: str | None = None) -> dict[str, Any]:
    line: dict[str, Any] = {"stock_item_id": item_id, "facility_id": WH1, "store_id": MAIN}
    if quantity is not None:
        line["quantity"] = quantity
    return line


async def receive(env: Env, sku_id: str, quantity: str, lot: str, number: str) -> dict[str, Any]:
    line = {"sku_id": sku_id, "facility_id": WH1, "quantity": quantity, "lot_code": lot}
    return await env.ok("receipt", [line], **doc("inbound_receipt", number))


async def produce(
    env: Env, number: str, consume: list[tuple[str, str]], sku_id: str, quantity: str, **line: Any
) -> str:
    """A production issue: consume the materials, then receive the product against the same issue."""
    issue = doc("stock_issue", number)
    await env.ok("consumption", [at(item, q) for item, q in consume], **issue)
    made = await env.ok(
        "receipt",
        [{"sku_id": sku_id, "facility_id": WH1, "quantity": quantity, "supplier_id": None, **line}],
        **issue,
    )
    assert {m["ledger_kind"] for m in made["movements"]} == {"production"}
    return str(made["movements"][0]["stock_item_id"])


async def test_a_raw_batch_is_traced_to_finished_goods_and_back(env: Env) -> None:
    received = await receive(env, BOLT, "100", "B-1", "RC-000001")
    assert received["document_number"] == "RC-000001"
    bolt = received["stock_items"][0]["id"]
    await env.ok("qc", [{**at(bolt, "90"), "decision": "pass"}], **doc("quality_inspection", "QC-000001"))
    await env.ok("qc", [{**at(bolt), "decision": "fail"}], **doc("quality_inspection", "QC-000001"))
    nut = (await receive(env, NUT, "50", "N-1", "RC-000002"))["stock_items"][0]["id"]

    by_receipt = (await env.get("/stock-items", document_id=received["document_id"])).json()["items"]
    assert [
        (i["code"], i["received"], i["on_hand"], i["on_hand_failed"], i["source_id"]) for i in by_receipt
    ] == [("B-1", "100.000000", "100.000000", "10.000000", received["document_id"])]

    stock = (await env.get("/stock", sku_id=BOLT)).json()["items"]
    by_status = {s["qc_status"]: s for s in stock}
    assert by_status["failed"]["source_number"] == "RC-000001"
    assert by_status["failed"]["qc_number"] == "QC-000001"
    assert by_status["passed"]["source_type"] == "inbound_receipt"

    mix = await produce(env, "IS-000001", [(bolt, "20"), (nut, "5")], FLOUR, "2")
    await env.ok("qc", [{**at(mix), "decision": "pass"}], **doc("quality_inspection", "QC-000002"))
    finished = await produce(env, "IS-000002", [(mix, "1.5")], NUT, "3", lot_code="FIN-1")

    forward = (await env.get(f"/stock-items/{bolt}/trace")).json()
    assert forward["item"]["origins"][0]["document_number"] == "RC-000001"
    [use] = forward["used_in"]
    assert (use["document"]["document_number"], use["quantity"]) == ("IS-000001", "20.000000")
    [made] = use["outputs"]
    assert (made["item"]["sku_code"], made["quantity"]) == ("FLOUR", "2.000000")
    [further] = made["used_in"]
    assert further["document"]["document_number"] == "IS-000002"
    assert [o["item"]["code"] for o in further["outputs"]] == ["FIN-1"]
    kinds = [(e["kind"], e["document_number"]) for e in forward["events"]]
    assert kinds[0] == ("receipt", "RC-000001")
    assert {("qc_fail", "QC-000001"), ("qc_pass", "QC-000001"), ("consumption", "IS-000001")} <= set(kinds)
    assert not forward["truncated"]

    back = (await env.get(f"/stock-items/{finished}/trace")).json()
    origin = back["item"]["origins"][0]
    assert (origin["kind"], origin["document_number"]) == ("production", "IS-000002")
    [flour] = back["inputs"]
    assert (flour["item"]["sku_code"], flour["document"]["document_number"]) == ("FLOUR", "IS-000002")
    materials = {
        (i["item"]["code"], i["quantity"], i["item"]["origins"][0]["document_number"])
        for i in flour["inputs"]
    }
    assert materials == {("B-1", "20.000000", "RC-000001"), ("N-1", "5.000000", "RC-000002")}


async def test_batches_are_found_by_code_or_receipt_number_even_when_used_up(env: Env) -> None:
    lot = (await receive(env, NUT, "5", "N-9", "RC-000042"))["stock_items"][0]
    await env.ok("consumption", [at(lot["id"], "5")], **doc("stock_issue", "IS-000009"))
    for q in ("N-9", "rc-000042"):
        found = (await env.get("/stock-items", q=q)).json()
        assert [(i["code"], i["on_hand"], i["source_number"]) for i in found["items"]] == [
            ("N-9", "0.000000", "RC-000042")
        ]
    hidden = await env.get(f"/stock-items/{lot['id']}/trace", headers=env.auth(["viewer"], ["WH-02"]))
    assert hidden.status_code == 404


CUSTOMER = {
    "customer_id": str(uuid.uuid4()),
    "customer_code": "BLR-RETAIL",
    "customer_name": "Bengaluru Retail",
}


async def test_dispatch_takes_passed_stock_and_traces_it_to_the_customer(env: Env) -> None:
    lot = (await receive(env, BOLT, "10", "B-7", "RC-000007"))["stock_items"][0]["id"]
    order_id = str(uuid.uuid4())
    note = {**doc("dispatch", "DN-000001"), **CUSTOMER, "customer_order_id": order_id}

    pending = await env.tx("dispatch", [at(lot, "2")], **note)
    assert (pending.status_code, pending.json()["code"]) == (409, "QC_PENDING")

    await env.ok("qc", [{**at(lot, "8"), "decision": "pass"}], **doc("quality_inspection", "QC-000007"))
    reserved = await env.ok(
        "reserve", [{**at(lot), "quantity": "5"}], **doc("customer_order", "SO-000001", order_id)
    )
    reservation = reserved["reservations"][0]["id"]

    sent = await env.ok(
        "dispatch",
        [{**at(lot, "6"), "reservation_id": reservation}],
        **note,
        customer_order_number="SO-000001",
    )
    assert [
        (m["ledger_kind"], m["from_status"], m["to_status"], m["quantity"]) for m in sent["movements"]
    ] == [("dispatch", "passed", None, "6.000000")]
    assert [(r["status"], r["open_quantity"]) for r in sent["reservations"]] == [("consumed", "0.000000")]

    too_much = await env.tx("dispatch", [at(lot, "3")], **note)
    assert (too_much.status_code, too_much.json()["code"]) == (409, "INSUFFICIENT_STOCK")

    trace = (await env.get(f"/stock-items/{lot}/trace")).json()
    [delivery] = trace["delivered_to"]
    assert (delivery["customer_code"], delivery["customer_order_number"], delivery["quantity"]) == (
        "BLR-RETAIL",
        "SO-000001",
        "6.000000",
    )
    assert ("dispatch", "DN-000001") in [(e["kind"], e["document_number"]) for e in trace["events"]]


async def test_only_production_receives_without_a_supplier(env: Env) -> None:
    refused = await env.tx(
        "receipt", [{"sku_id": NUT, "facility_id": WH1, "quantity": "1", "supplier_id": None}]
    )
    assert (refused.status_code, refused.json()["code"]) == (422, "SUPPLIER_REQUIRED")
