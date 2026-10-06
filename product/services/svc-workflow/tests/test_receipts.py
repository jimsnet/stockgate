"""Receipts and the QC inspections they open, with inventory's answers delivered through the real handlers."""

from __future__ import annotations

import uuid

from .helpers import BOLT, FLOUR, MAIN, NUT, WH1, WH2, Env, movement, ok

ITEM_A = str(uuid.uuid4())
ITEM_B = str(uuid.uuid4())


async def draft(env: Env, **extra: object) -> dict[str, object]:
    body = {"facility_id": WH1, "source_ref": "PO-1", "lines": [{"sku_id": BOLT, "quantity": "10"}], **extra}
    return ok(await env.post("/receipts", body), 201)


async def test_posting_a_receipt_asks_inventory_and_opens_an_inspection_for_pending_stock(env: Env) -> None:
    receipt = await draft(
        env, lines=[{"sku_id": BOLT, "quantity": "10", "lot_code": "l-1"}, {"sku_id": NUT, "quantity": "4"}]
    )
    assert (receipt["number"], receipt["status"]) == ("RC-000001", "draft")
    posted = ok(await env.post(f"/receipts/{receipt['id']}/post"), 202)
    assert posted["status"] == "posting"
    tx = await env.last_request()
    assert tx["kind"] == "receipt" and tx["document_type"] == "inbound_receipt"
    assert tx["idempotency_key"] == f"wf:{receipt['id']}:post:1"
    assert tx["lines"][0] == {"sku_id": BOLT, "facility_id": WH1, "quantity": "10.000000", "lot_code": "L-1"}

    movements = [movement(ITEM_A, BOLT, "10", "pending"), movement(ITEM_B, NUT, "4", "passed")]
    await env.answer("inventory.stock_received", tx, movements=movements)
    await env.answer("inventory.stock_received", tx, movements=movements)  # a redelivery changes nothing
    receipt = ok(await env.get(f"/receipts/{receipt['id']}"))
    assert receipt["status"] == "posted" and receipt["posted_at"]
    inspections = ok(await env.get("/inspections", status="open"))
    assert inspections["total"] == 1
    inspection = ok(await env.get(f"/inspections/{receipt['inspection_id']}"))
    assert (inspection["number"], inspection["source_number"]) == ("QC-000001", "RC-000001")
    assert [(line["stock_item_id"], line["quantity"]) for line in inspection["lines"]] == [
        (ITEM_A, "10.000000")
    ]
    statuses = [e["payload"]["status"] for e in await env.outbox("workflow.document_status_changed")]
    assert statuses == ["draft", "posting", "posted", "open"]


async def test_a_rejected_posting_returns_the_receipt_to_draft_and_a_retry_uses_a_new_key(env: Env) -> None:
    receipt = await draft(env)
    ok(await env.post(f"/receipts/{receipt['id']}/post"), 202)
    first = await env.last_request()
    await env.reject(first, "SKU_INACTIVE")
    receipt = ok(await env.get(f"/receipts/{receipt['id']}"))
    assert receipt["status"] == "draft"
    assert receipt["last_error"]["code"] == "SKU_INACTIVE"
    ok(await env.post(f"/receipts/{receipt['id']}/post"), 202)
    second = await env.last_request()
    assert second["idempotency_key"].endswith(":post:2")
    await env.answer("inventory.stock_received", first)  # a late answer to the first attempt is ignored
    assert ok(await env.get(f"/receipts/{receipt['id']}"))["status"] == "posting"


async def test_receipt_validation(env: Env) -> None:
    response = await env.post(
        "/receipts", {"facility_id": WH1, "lines": [{"sku_id": FLOUR, "quantity": "1.0001"}]}
    )
    assert response.json()["code"] == "QUANTITY_PRECISION"
    response = await env.post(
        "/receipts",
        {"facility_id": WH1, "lines": [{"sku_id": NUT, "quantity": "1", "groups": [{"quantity": "1"}]}]},
    )
    assert response.json()["code"] == "FIELD_NOT_APPLICABLE"
    response = await env.post(
        "/receipts", {"facility_id": WH1, "lines": [{"sku_id": str(uuid.uuid4()), "quantity": "1"}]}
    )
    assert (response.status_code, response.json()["code"]) == (422, "SKU_NOT_FOUND")
    empty = ok(await env.post("/receipts", {"facility_id": WH1}), 201)
    assert (await env.post(f"/receipts/{empty['id']}/post")).json()["code"] == "NO_LINES"
    outside = env.auth(["operator"], scopes=["WH-02"])
    assert (await env.post("/receipts", {"facility_id": WH1}, outside)).status_code == 403
    assert ok(await env.get("/receipts", outside))["total"] == 0
    viewer = env.auth(["viewer"])
    assert (await env.post("/receipts", {"facility_id": WH2}, viewer)).status_code == 403


async def test_edit_and_cancel_only_while_draft_with_optional_if_match(env: Env) -> None:
    receipt = await draft(env)
    path = f"/receipts/{receipt['id']}"
    stale = await env.client.put(
        "/api/workflow/v1" + path,
        json={"facility_id": WH1, "lines": []},
        headers={**env.operator, "If-Match": '"99"'},
    )
    assert stale.status_code == 412
    edited = ok(
        await env.put(
            path, {"facility_id": WH1, "store_id": MAIN, "lines": [{"sku_id": NUT, "quantity": "2"}]}
        )
    )
    assert edited["version"] == 2 and edited["lines"][0]["sku_code"] == "NUT"
    assert ok(await env.post(f"{path}/cancel"))["status"] == "cancelled"
    assert (await env.post(f"{path}/post")).json()["code"] == "INVALID_STATUS"


async def test_inspection_decisions_and_completion_post_one_qc_transaction(env: Env) -> None:
    receipt = await draft(env)
    ok(await env.post(f"/receipts/{receipt['id']}/post"), 202)
    await env.answer(
        "inventory.stock_received",
        await env.last_request(),
        movements=[
            movement(ITEM_A, BOLT, "6", "pending"),
            movement(ITEM_B, BOLT, "4", "pending", code="L-2"),
        ],
    )
    inspection_id = ok(await env.get(f"/receipts/{receipt['id']}"))["inspection_id"]
    path = f"/inspections/{inspection_id}"
    assert (await env.post(f"{path}/complete", headers=env.inspector)).json()["code"] == "UNDECIDED_LINES"
    wrong = await env.put(
        f"{path}/decisions",
        {"lines": [{"line_no": 1, "passed_quantity": "5", "failed_quantity": "0"}]},
        env.inspector,
    )
    assert wrong.json()["code"] == "DECISION_TOTAL_MISMATCH"
    no_reason = await env.put(
        f"{path}/decisions",
        {"lines": [{"line_no": 1, "passed_quantity": "5", "failed_quantity": "1"}]},
        env.inspector,
    )
    assert no_reason.status_code == 422
    assert (
        await env.put(
            f"{path}/decisions", {"lines": [{"line_no": 1, "passed_quantity": "6", "failed_quantity": "0"}]}
        )
    ).status_code == 403
    decided = ok(
        await env.put(
            f"{path}/decisions",
            {
                "lines": [
                    {"line_no": 1, "passed_quantity": "5", "failed_quantity": "1", "reason_code": "damaged"},
                    {"line_no": 2, "passed_quantity": "4", "failed_quantity": "0"},
                ]
            },
            env.inspector,
        )
    )
    assert decided["decided_count"] == 2
    assert ok(await env.post(f"{path}/complete", headers=env.inspector), 202)["status"] == "posting"
    tx = await env.last_request()
    assert tx["kind"] == "qc"
    assert [(line["stock_item_id"], line["decision"], line["quantity"]) for line in tx["lines"]] == [
        (ITEM_A, "pass", "5.000000"),
        (ITEM_A, "fail", "1.000000"),
        (ITEM_B, "pass", "4.000000"),
    ]
    assert tx["lines"][1]["reason_code"] == "damaged"
    await env.answer("inventory.qc_passed", tx)
    await env.answer("inventory.qc_failed", tx)
    done = ok(await env.get(path))
    assert done["status"] == "completed" and done["completed_by"] == "user-from-request"
    assert ok(await env.get("/inspections", status="open"))["total"] == 0
