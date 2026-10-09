from __future__ import annotations

from typing import Any

from .helpers import ACME, BOLT, FARCO, FLOUR, OLDCO, WH1, WH2, Env, ok, problem


def order(supplier: str = ACME, facility: str = WH1, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "supplier_id": supplier,
        "facility_id": facility,
        "expected_date": "2026-10-20",
        "lines": [
            {"sku_id": BOLT, "quantity": "100"},
            {"sku_id": FLOUR, "quantity": "12.5", "unit_price": "42"},
        ],
    }
    return {**body, **extra}


async def create(env: Env, **extra: Any) -> dict[str, Any]:
    return ok(await env.post("/purchase-orders", order(**extra), env.purchasing), 201)


async def threshold(env: Env, amount: str, **extra: Any) -> None:
    ok(await env.put("/settings", {"po_approval_threshold": amount, **extra}, env.admin))


async def test_draft_is_priced_and_taxed_by_place_of_supply(env: Env) -> None:
    po = await create(env)
    assert po["number"] == "PO-000001" and po["status"] == "draft"
    assert (po["supplier_code"], po["facility_code"], po["currency"]) == ("ACME", "WH-01", "INR")
    assert po["place"] == "intra" and po["payment_terms_days"] == 30
    bolt, flour = po["lines"]
    # price defaults to the SKU's purchase price, category to the SKU's
    assert (bolt["unit_price"], bolt["tax_category"], bolt["net_amount"]) == ("10.0000", "GST18", "1000.00")
    assert [(t["code"], t["amount"]) for t in bolt["taxes"]] == [("CGST", "90.00"), ("SGST", "90.00")]
    assert (flour["net_amount"], flour["tax_amount"]) == ("525.00", "26.26")
    assert (bolt["expected_date"], bolt["facility_id"]) == ("2026-10-20", WH1)
    assert (po["subtotal"], po["tax_total"], po["total"]) == ("1525.00", "206.26", "1731.26")
    assert [h["action"] for h in po["history"]] == ["create"]

    # a supplier in another state is charged IGST
    other = await create(env, supplier=FARCO)
    assert other["place"] == "inter"
    assert [t["code"] for t in other["lines"][0]["taxes"]] == ["IGST"]


async def test_draft_validation(env: Env) -> None:
    problem(
        await env.post("/purchase-orders", order(supplier=OLDCO), env.purchasing), 409, "SUPPLIER_INACTIVE"
    )
    body = order(lines=[{"sku_id": BOLT, "quantity": "1.5"}])
    problem(await env.post("/purchase-orders", body, env.purchasing), 422, "QUANTITY_PRECISION")
    body = order(currency="USD")
    problem(await env.post("/purchase-orders", body, env.purchasing), 422, "EXCHANGE_RATE_REQUIRED")
    po = ok(
        await env.post("/purchase-orders", order(currency="USD", exchange_rate="83.5"), env.purchasing), 201
    )
    assert (po["currency"], po["exchange_rate"]) == ("USD", "83.5")
    # sales may not raise purchase orders
    problem(await env.post("/purchase-orders", order(), env.sales), 403, "ROLE_NOT_ALLOWED")


async def test_only_drafts_are_edited(env: Env) -> None:
    po = await create(env)
    changed = ok(
        await env.put(
            f"/purchase-orders/{po['id']}",
            order(lines=[{"sku_id": BOLT, "quantity": "5", "facility_id": WH2}]),
            env.purchasing,
        )
    )
    assert changed["version"] == po["version"] + 1 and changed["total"] == "59.00"
    assert changed["lines"][0]["facility_id"] == WH2
    ok(await env.post(f"/purchase-orders/{po['id']}/submit", headers=env.purchasing))
    problem(await env.put(f"/purchase-orders/{po['id']}", order(), env.purchasing), 409, "INVALID_STATUS")


async def test_approval_above_threshold_and_not_by_the_author(env: Env) -> None:
    await threshold(env, "1000", over_receipt_tolerance_pct="5")
    po = await create(env)
    submitted = ok(await env.post(f"/purchase-orders/{po['id']}/submit", headers=env.purchasing))
    assert submitted["status"] == "submitted" and submitted["approval_required"] is True
    # the purchaser is not an approver; a supervisor who wrote it could not approve it either
    problem(
        await env.post(f"/purchase-orders/{po['id']}/approve", headers=env.purchasing),
        403,
        "ROLE_NOT_ALLOWED",
    )
    rejected = ok(
        await env.post(f"/purchase-orders/{po['id']}/reject", {"reason": "Wrong supplier"}, env.supervisor)
    )
    assert rejected["status"] == "draft" and rejected["review_note"] == "Wrong supplier"
    ok(await env.post(f"/purchase-orders/{po['id']}/submit", headers=env.purchasing))
    approved = ok(await env.post(f"/purchase-orders/{po['id']}/approve", headers=env.supervisor))
    assert approved["status"] == "approved" and approved["approved_by"] == "supervisor-1"
    assert approved["over_receipt_tolerance_pct"] == "5"
    assert [h["action"] for h in approved["history"]] == ["create", "submit", "reject", "submit", "approve"]

    own = ok(await env.post("/purchase-orders", order(), env.supervisor), 201)
    ok(await env.post(f"/purchase-orders/{own['id']}/submit", headers=env.supervisor))
    problem(
        await env.post(f"/purchase-orders/{own['id']}/approve", headers=env.supervisor), 403, "SELF_APPROVAL"
    )


async def test_small_orders_are_approved_on_submit(env: Env) -> None:
    await threshold(env, "5000")
    po = await create(env)
    approved = ok(await env.post(f"/purchase-orders/{po['id']}/submit", headers=env.purchasing))
    assert approved["status"] == "approved" and approved["approval_required"] is False
    assert approved["approved_by"] == "system:threshold"
    # the threshold is in the base currency
    usd = ok(
        await env.post("/purchase-orders", order(currency="USD", exchange_rate="83"), env.purchasing), 201
    )
    submitted = ok(await env.post(f"/purchase-orders/{usd['id']}/submit", headers=env.purchasing))
    assert submitted["status"] == "submitted"


async def test_lifecycle_events_and_receiving_progress(env: Env) -> None:
    await threshold(env, "100000")
    po = await create(env)
    ok(await env.post(f"/purchase-orders/{po['id']}/submit", headers=env.purchasing))
    sent = ok(await env.post(f"/purchase-orders/{po['id']}/send", headers=env.purchasing))
    assert sent["status"] == "sent" and sent["sent_at"]
    snapshots = await env.outbox("commerce.purchase_order_changed")
    assert [s["status"] for s in snapshots] == ["approved", "sent"]
    assert snapshots[-1]["lines"][0]["quantity"] == "100.000000"
    assert snapshots[-1]["topic"] == "wms.commerce.events"
    statuses = await env.outbox("commerce.document_status_changed")
    assert [s["status"] for s in statuses] == ["draft", "approved", "sent"]

    bolt, flour = sent["lines"]

    async def progress(*lines: tuple[str, str, str, str]) -> dict[str, Any]:
        await env.event(
            "workflow.po_line_progress",
            {
                "purchase_order_id": po["id"],
                "lines": [
                    {"po_line_id": i, "received": r, "accepted": a, "rejected": x} for i, r, a, x in lines
                ],
            },
            actor="clerk-1",
        )
        return ok(await env.get(f"/purchase-orders/{po['id']}"))

    after = await progress((bolt["id"], "60", "0", "0"))
    assert after["status"] == "partially_received"
    assert (after["lines"][0]["received_qty"], after["lines"][0]["open_qty"]) == ("60.000000", "40.000000")
    problem(await env.post(f"/purchase-orders/{po['id']}/cancel", {"reason": "x"}, env.purchasing), 409,
            "INVALID_STATUS")  # fmt: skip
    after = await progress((bolt["id"], "100", "95", "5"), (flour["id"], "12.5", "12.5", "0"))
    assert after["status"] == "received"
    assert (after["lines"][0]["accepted_qty"], after["lines"][0]["rejected_qty"]) == ("95.000000", "5.000000")
    assert (await env.outbox("commerce.purchase_order_changed"))[-1]["status"] == "received"


async def test_cancel_and_short_close(env: Env) -> None:
    await threshold(env, "100000")
    draft = await create(env)
    problem(
        await env.post(f"/purchase-orders/{draft['id']}/cancel", {}, env.purchasing), 422, "VALIDATION_ERROR"
    )
    cancelled = ok(
        await env.post(f"/purchase-orders/{draft['id']}/cancel", {"reason": "Dup"}, env.purchasing)
    )
    assert cancelled["status"] == "cancelled"
    po = await create(env)
    ok(await env.post(f"/purchase-orders/{po['id']}/submit", headers=env.purchasing))
    closed = ok(await env.post(f"/purchase-orders/{po['id']}/short-close", {"reason": "Rest is late"},
                               env.purchasing))  # fmt: skip
    assert closed["status"] == "short_closed" and closed["closed_at"]


async def test_submit_needs_lines_and_a_known_place(env: Env) -> None:
    empty = ok(await env.post("/purchase-orders", order(lines=[]), env.purchasing), 201)
    problem(await env.post(f"/purchase-orders/{empty['id']}/submit", headers=env.purchasing), 422, "NO_LINES")
    await env.event(
        "catalog.supplier_updated",
        {"id": ACME, "code": "ACME", "name": "Acme Ltd", "address": None, "currency": "INR", "status": "active",
         "version": 2},
    )  # fmt: skip
    po = await create(env)
    assert po["place"] is None
    problem(
        await env.post(f"/purchase-orders/{po['id']}/submit", headers=env.purchasing),
        422,
        "PLACE_OF_SUPPLY_UNKNOWN",
    )


async def test_list_filters_and_scopes(env: Env) -> None:
    await create(env)
    await create(env, supplier=FARCO, facility=WH2)
    listed = ok(await env.get("/purchase-orders", env.viewer))
    assert listed["total"] == 2 and listed["items"][0]["number"] == "PO-000002"
    assert listed["items"][0]["line_count"] == 2
    assert ok(await env.get("/purchase-orders", q="farco"))["total"] == 1
    assert ok(await env.get("/purchase-orders", status="draft", sort="total"))["total"] == 2
    scoped = env.auth(["viewer"], ["WH-01"])
    only = ok(await env.get("/purchase-orders", scoped))
    assert [i["facility_code"] for i in only["items"]] == ["WH-01"]
    problem(
        await env.get(f"/purchase-orders/{listed['items'][0]['id']}", scoped), 403, "FACILITY_OUT_OF_SCOPE"
    )
