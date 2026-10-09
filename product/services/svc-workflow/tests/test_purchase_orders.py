from __future__ import annotations

import uuid
from typing import Any

from .helpers import ACME, BOLT, NUT, OLDCO, WH1, WH1_A, WH2, Env, movement, ok

PO = "70000000-0000-4000-8000-000000000001"
L1 = "71000000-0000-4000-8000-000000000001"  # 10 BOLT to WH-01
L2 = "71000000-0000-4000-8000-000000000002"  # 4 NUT to WH-01
L3 = "71000000-0000-4000-8000-000000000003"  # 5 BOLT to WH-02
ITEM_A = str(uuid.uuid4())
ITEM_B = str(uuid.uuid4())


async def order(env: Env, status: str = "sent", version: int = 1, tolerance: str = "10") -> None:
    await env.event(
        "commerce.purchase_order_changed",
        {
            "id": PO,
            "number": "PO-000001",
            "status": status,
            "supplier_id": ACME,
            "facility_id": WH1,
            "over_receipt_tolerance_pct": tolerance,
            "version": version,
            "lines": [
                {
                    "id": L1,
                    "line_no": 1,
                    "sku_id": BOLT,
                    "quantity": "10",
                    "facility_id": WH1,
                    "expected_date": "2026-10-20",
                },
                {
                    "id": L2,
                    "line_no": 2,
                    "sku_id": NUT,
                    "quantity": "4",
                    "facility_id": WH1,
                    "expected_date": None,
                },
                {
                    "id": L3,
                    "line_no": 3,
                    "sku_id": BOLT,
                    "quantity": "5",
                    "facility_id": WH2,
                    "expected_date": None,
                },
            ],  # fmt: skip
        },
        actor="buyer-1",
    )


def receipt(lines: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {"facility_id": WH1, "supplier_id": ACME, "purchase_order_id": PO, "lines": lines, **extra}


async def test_the_copy_follows_newer_versions_only(env: Env) -> None:
    await order(env, version=2)
    await order(env, status="cancelled", version=1)
    rows = await env.rows("SELECT status, version FROM workflow.purchase_orders")
    assert rows == [{"status": "sent", "version": 2}]
    assert len(await env.rows("SELECT id FROM workflow.purchase_order_lines")) == 3


async def test_open_orders_for_the_receipt_form(env: Env) -> None:
    await order(env)
    open_ = ok(await env.get("/purchase-orders/open", supplier_id=ACME))
    assert [o["number"] for o in open_] == ["PO-000001"]
    assert [(line["sku_code"], line["open"]) for line in open_[0]["lines"]] == [
        ("BOLT", "10.000000"),
        ("NUT", "4.000000"),
        ("BOLT", "5.000000"),
    ]
    assert ok(await env.get("/purchase-orders/open", supplier_id=OLDCO)) == []
    await order(env, status="received", version=2)
    assert ok(await env.get("/purchase-orders/open")) == []


async def test_receipt_lines_must_fit_the_order(env: Env) -> None:
    async def refused(body: dict[str, Any]) -> str:
        response = await env.post("/receipts", body)
        assert response.status_code in (409, 422), response.text
        return str(response.json()["code"])

    assert await refused(receipt([{"sku_id": BOLT, "quantity": "1"}])) == "PURCHASE_ORDER_NOT_FOUND"
    await order(env)
    body = receipt([{"sku_id": BOLT, "quantity": "1", "po_line_id": L1}], purchase_order_id=None)
    assert await refused(body) == "PURCHASE_ORDER_REQUIRED"
    assert await refused(receipt([], supplier_id=OLDCO)) in ("SUPPLIER_INACTIVE",)
    assert (
        await refused(receipt([{"sku_id": NUT, "quantity": "1", "po_line_id": L1}])) == "PO_LINE_SKU_MISMATCH"
    )
    unknown = str(uuid.uuid4())
    assert (
        await refused(receipt([{"sku_id": BOLT, "quantity": "1", "po_line_id": unknown}]))
        == "PO_LINE_NOT_FOUND"
    )
    assert (
        await refused(receipt([{"sku_id": BOLT, "quantity": "1", "po_line_id": L3}]))
        == "PO_LINE_FACILITY_MISMATCH"
    )
    # a facility below the delivery facility is fine
    ok(await env.post("/receipts", receipt([{"sku_id": BOLT, "quantity": "1", "po_line_id": L1}], facility_id=WH1_A)),
       201)  # fmt: skip
    await order(env, status="short_closed", version=2)
    assert await refused(receipt([])) == "PURCHASE_ORDER_NOT_RECEIVABLE"


async def test_over_receipt_beyond_the_tolerance_is_refused(env: Env) -> None:
    await order(env, tolerance="10")
    first = ok(
        await env.post("/receipts", receipt([{"sku_id": BOLT, "quantity": "8", "po_line_id": L1}])), 201
    )
    second = ok(
        await env.post("/receipts", receipt([{"sku_id": BOLT, "quantity": "4", "po_line_id": L1}])), 201
    )
    ok(await env.post(f"/receipts/{first['id']}/post"), 202)
    # 8 being posted + 4 = 12 > 10 × 1.10
    refused = (await env.post(f"/receipts/{second['id']}/post")).json()
    assert refused["code"] == "OVER_RECEIPT" and refused["extras"]["allowed"] == "11"
    third = ok(
        await env.post("/receipts", receipt([{"sku_id": BOLT, "quantity": "3", "po_line_id": L1}])), 201
    )
    assert ok(await env.post(f"/receipts/{third['id']}/post"), 202)["status"] == "posting"


async def test_progress_is_reported_after_posting_and_after_qc(env: Env) -> None:
    await order(env)
    draft = ok(
        await env.post(
            "/receipts",
            receipt(
                [
                    {"sku_id": BOLT, "quantity": "6", "po_line_id": L1},
                    {"sku_id": NUT, "quantity": "4", "po_line_id": L2},
                ]
            ),
        ),
        201,
    )
    assert (draft["purchase_order_id"], draft["purchase_order_number"]) == (PO, "PO-000001")
    assert draft["lines"][0]["po_line_id"] == L1
    ok(await env.post(f"/receipts/{draft['id']}/post"), 202)
    await env.answer(
        "inventory.stock_received",
        await env.last_request(),
        movements=[
            movement(ITEM_A, BOLT, "6", "pending"),
            movement(ITEM_B, NUT, "4", "available", code="L-2"),
        ],
    )
    reports = await env.outbox("workflow.po_line_progress")
    lines = {line["po_line_id"]: line for line in reports[-1]["payload"]["lines"]}
    assert (lines[L1]["received"], lines[L1]["accepted"]) == ("6.000000", "0")
    assert (lines[L2]["received"], lines[L2]["accepted"]) == ("4.000000", "4.000000")
    assert lines[L3]["received"] == "0"

    inspection = ok(await env.get(f"/receipts/{draft['id']}"))["inspection_id"]
    path = f"/inspections/{inspection}"
    decision = {"line_no": 1, "passed_quantity": "5", "failed_quantity": "1", "reason_code": "damaged"}
    ok(await env.put(f"{path}/decisions", {"lines": [decision]}, env.inspector))
    ok(await env.post(f"{path}/complete", headers=env.inspector), 202)
    await env.answer("inventory.qc_passed", await env.last_request())
    reports = await env.outbox("workflow.po_line_progress")
    lines = {line["po_line_id"]: line for line in reports[-1]["payload"]["lines"]}
    assert (lines[L1]["accepted"], lines[L1]["rejected"]) == ("5.000000", "1.000000")
    out = ok(await env.get(f"/receipts/{draft['id']}"))
    assert (out["lines"][0]["accepted_quantity"], out["lines"][0]["rejected_quantity"]) == (
        "5.000000",
        "1.000000",
    )
    assert ok(await env.get("/receipts", q="PO-000001"))["items"][0]["purchase_order_number"] == "PO-000001"


async def test_receipts_without_an_order_report_nothing(env: Env) -> None:
    draft = ok(await env.post("/receipts", {"facility_id": WH1, "supplier_id": ACME,
                                            "lines": [{"sku_id": NUT, "quantity": "1"}]}), 201)  # fmt: skip
    ok(await env.post(f"/receipts/{draft['id']}/post"), 202)
    await env.answer("inventory.stock_received", await env.last_request(), movements=[])
    assert await env.outbox("workflow.po_line_progress") == []
