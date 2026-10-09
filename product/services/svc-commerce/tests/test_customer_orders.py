from __future__ import annotations

import uuid
from typing import Any

from .helpers import AWAYCO, BOLT, FLOUR, HOMECO, WH1, WIDGET, Env, ok, problem

PROGRESS = "workflow.customer_order_progress"
DISPATCHED = "workflow.dispatch_posted"


def order_body(customer: str = HOMECO, **extra: Any) -> dict[str, Any]:
    """10 widgets made to order (250.00, GST 18 %) and 100 bolts from stock at 12.00."""
    return {
        "customer_id": customer,
        "facility_id": WH1,
        "customer_ref": "PO-7781",
        "lines": [
            {"sku_id": WIDGET, "mode": "make", "quantity": "10"},
            {"sku_id": BOLT, "quantity": "100", "unit_price": "12"},
        ],
        **extra,
    }


async def create(env: Env, body: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> Any:
    return ok(await env.post("/customer-orders", body or order_body(), headers or env.sales), 201)


async def act(env: Env, order: dict[str, Any], action: str, headers: dict[str, str], **body: Any) -> Any:
    return ok(await env.post(f"/customer-orders/{order['id']}/{action}", body, headers))


def progress(order: dict[str, Any], **per_line: dict[str, Any]) -> dict[str, Any]:
    lines = {line["sku_code"]: line for line in order["lines"]}
    return {
        "customer_order_id": order["id"],
        "error": None,
        "lines": [{"line_id": lines[code]["id"], **values} for code, values in per_line.items()],
    }


async def test_priced_confirmed_started_and_ready(env: Env) -> None:
    order = await create(env)
    assert order["number"] == "SO-000001"
    assert order["status"] == "draft"
    assert order["place"] == "intra"
    widget, bolt = order["lines"]
    assert (widget["mode"], widget["unit_price"], widget["net_amount"]) == ("make", "250.0000", "2500.00")
    assert (bolt["mode"], bolt["net_amount"], bolt["tax_amount"]) == ("from_stock", "1200.00", "216.00")
    assert order["total"] == "4366.00"
    assert [t["code"] for t in order["taxes"]] == ["CGST", "SGST"]

    order = await act(env, order, "confirm", env.sales)
    assert order["status"] == "confirmed"
    assert order["approval_reasons"] == []
    assert order["credit"] == {"limit": None, "exposure": "0.00", "order": "4366.00", "over": False}
    problem(await env.post(f"/customer-orders/{order['id']}/start", {}, env.viewer), 403, "ROLE_NOT_ALLOWED")
    order = await act(env, order, "start", env.sales)
    assert order["status"] == "in_progress"
    changed = (await env.outbox("commerce.customer_order_changed"))[-1]
    assert changed["status"] == "in_progress"
    assert changed["topic"] == "wms.commerce.events"
    assert [(line["sku_id"], line["mode"], line["quantity"]) for line in changed["lines"]] == [
        (WIDGET, "make", "10.000000"),
        (BOLT, "from_stock", "100.000000"),
    ]

    issue = {"id": "70000000-0000-4000-8000-000000000001", "number": "PR-000001", "status": "draft"}
    production = [{**issue, "sku_id": WIDGET, "quantity": "10", "made": "0"}]
    await env.event(
        PROGRESS, progress(order, WIDGET={"made": "0", "production": production}, BOLT={"reserved": "100"})
    )
    order = ok(await env.get(f"/customer-orders/{order['id']}"))
    assert order["status"] == "in_progress"
    widget, bolt = order["lines"]
    assert widget["production"][0]["number"] == "PR-000001"
    assert (widget["available_qty"], bolt["available_qty"]) == ("0.000000", "100.000000")

    await env.event(PROGRESS, progress(order, WIDGET={"made": "10", "production": production}))
    order = ok(await env.get(f"/customer-orders/{order['id']}"))
    assert order["status"] == "ready"
    assert [h["action"] for h in order["history"]] == ["create", "confirm", "start", "progress"]


async def test_credit_limit_needs_an_approver(env: Env) -> None:
    # 40 widgets to Karnataka: 10,000 + 18 % IGST = 11,800 against a 10,000 limit
    body = order_body(AWAYCO, lines=[{"sku_id": WIDGET, "quantity": "40"}])
    order = await create(env, body)
    assert order["place"] == "inter"
    order = await act(env, order, "confirm", env.sales)
    assert order["status"] == "submitted"
    assert order["approval_reasons"] == ["credit_limit"]
    assert order["credit"] == {"limit": "10000.00", "exposure": "0.00", "order": "11800.00", "over": True}
    problem(await env.post(f"/customer-orders/{order['id']}/approve", {}, env.sales), 403, "ROLE_NOT_ALLOWED")
    order = await act(env, order, "approve", env.supervisor, note="Advance received")
    assert order["status"] == "confirmed"
    assert order["approved_by"] == "supervisor-1"

    # the first order now counts against the limit: even one more widget is over it
    small = await create(env, order_body(AWAYCO, lines=[{"sku_id": WIDGET, "quantity": "1"}]))
    small = await act(env, small, "confirm", env.sales)
    assert small["status"] == "submitted"
    assert small["credit"]["exposure"] == "11800.00"
    small = await act(env, small, "reject", env.supervisor, reason="Wait for payment")
    assert (small["status"], small["review_note"]) == ("draft", "Wait for payment")


async def test_tenant_may_want_every_order_approved(env: Env) -> None:
    ok(await env.put("/settings", {"order_approval_required": True}, env.admin))
    order = await create(env, headers=env.supervisor)
    order = await act(env, order, "confirm", env.supervisor)
    assert (order["status"], order["approval_reasons"]) == ("submitted", ["approval_required"])
    problem(
        await env.post(f"/customer-orders/{order['id']}/approve", {}, env.supervisor), 403, "SELF_APPROVAL"
    )
    order = await act(env, order, "withdraw", env.supervisor)
    assert order["status"] == "draft"


async def test_entry_rules(env: Env) -> None:
    body = order_body(lines=[{"sku_id": FLOUR, "mode": "make", "quantity": "1", "unit_price": "1"}])
    problem(await env.post("/customer-orders", body, env.sales), 422, "NOT_MADE")
    body = order_body(lines=[{"sku_id": BOLT, "quantity": "1"}])
    problem(await env.post("/customer-orders", body, env.sales), 422, "PRICE_REQUIRED")
    body = order_body(lines=[{"sku_id": WIDGET, "quantity": "1"}, {"sku_id": WIDGET, "quantity": "2"}])
    problem(await env.post("/customer-orders", body, env.sales), 422, "DUPLICATE_SKU")
    problem(await env.post("/customer-orders", order_body(), env.purchasing), 403, "ROLE_NOT_ALLOWED")
    order = await create(env, order_body(lines=[]))
    problem(await env.post(f"/customer-orders/{order['id']}/confirm", {}, env.sales), 422, "NO_LINES")
    changed = ok(
        await env.put(
            f"/customer-orders/{order['id']}",
            order_body(lines=[{"sku_id": WIDGET, "quantity": "2", "unit_price": "240"}]),
            env.sales,
        )
    )
    assert changed["total"] == "566.40"


async def test_cancel_until_dispatched(env: Env) -> None:
    order = await create(env)
    order = await act(env, order, "confirm", env.sales)
    order = await act(env, order, "start", env.sales)
    order = await act(env, order, "cancel", env.sales, reason="Customer changed their mind")
    assert order["status"] == "cancelled"
    assert (await env.outbox("commerce.customer_order_changed"))[-1]["status"] == "cancelled"

    other = await create(env)
    other = await act(env, other, "confirm", env.sales)
    other = await act(env, other, "start", env.sales)
    await env.rows(
        "UPDATE commerce.customer_order_lines SET dispatched_qty = 1 WHERE customer_order_id = :o RETURNING id",
        o=other["id"],
    )
    response = await env.post(f"/customer-orders/{other['id']}/cancel", {"reason": "x"}, env.sales)
    problem(response, 409, "ORDER_HAS_DISPATCHES")


def dispatch(order: dict[str, Any], number: str, **quantities: str) -> dict[str, Any]:
    lines = {line["sku_code"]: line for line in order["lines"]}
    return {
        "id": str(uuid.uuid4()),
        "number": number,
        "customer_order_id": order["id"],
        "customer_id": order["customer_id"],
        "facility_id": WH1,
        "dispatched_at": "2026-10-09T10:00:00+00:00",
        "transport": {"vehicle_number": "MH12AB1234"},
        "lines": [
            {"order_line_id": lines[code]["id"], "sku_id": lines[code]["sku_id"], "quantity": q}
            for code, q in quantities.items()
        ],
        "items": [],
    }


async def test_dispatches_move_the_order_on_and_are_kept_for_invoicing(env: Env) -> None:
    order = await create(env)
    order = await act(env, order, "confirm", env.sales)
    order = await act(env, order, "start", env.sales)
    first = dispatch(order, "DN-000001", BOLT="60")
    await env.event(DISPATCHED, first)
    await env.event(DISPATCHED, first)  # delivered twice: counted once
    order = ok(await env.get(f"/customer-orders/{order['id']}"))
    assert order["status"] == "partially_dispatched"
    assert {line["sku_code"]: line["dispatched_qty"] for line in order["lines"]} == {
        "WIDGET": "0.000000",
        "BOLT": "60.000000",
    }
    assert (await env.outbox("commerce.customer_order_changed"))[-1]["status"] == "partially_dispatched"
    cancel = await env.post(f"/customer-orders/{order['id']}/cancel", {"reason": "x"}, env.sales)
    problem(cancel, 409, "INVALID_STATUS")

    await env.event(DISPATCHED, dispatch(order, "DN-000002", BOLT="40", WIDGET="10"))
    order = ok(await env.get(f"/customer-orders/{order['id']}"))
    assert order["status"] == "dispatched"
    assert [h["note"] for h in order["history"] if h["action"] == "dispatch"] == ["DN-000001", "DN-000002"]
    kept = await env.rows(
        "SELECT number, invoice_status FROM commerce.dispatches WHERE customer_order_id = :o ORDER BY number",
        o=order["id"],
    )
    assert [(r["number"], r["invoice_status"]) for r in kept] == [
        ("DN-000001", "open"),
        ("DN-000002", "open"),
    ]


async def test_workflow_problems_are_shown(env: Env) -> None:
    order = await create(env)
    order = await act(env, order, "confirm", env.sales)
    order = await act(env, order, "start", env.sales)
    error = {"code": "INSUFFICIENT_STOCK", "detail": "Not enough BOLT"}
    no_recipe = {"code": "NO_ACTIVE_RECIPE"}
    payload = {**progress(order, WIDGET={"problem": no_recipe}), "error": error}
    await env.event(PROGRESS, payload)
    order = ok(await env.get(f"/customer-orders/{order['id']}"))
    assert order["workflow_error"]["code"] == "INSUFFICIENT_STOCK"
    assert order["lines"][0]["problem"] == no_recipe
    assert order["status"] == "in_progress"
