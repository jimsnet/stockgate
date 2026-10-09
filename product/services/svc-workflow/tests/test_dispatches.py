"""Dispatches: order lines taken from the order's reservations first, picked by scan, posted to inventory."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .helpers import NUT, WH1, Env, movement, ok
from .test_customer_orders import BREAD, LINES, ORDER, held, started

POSTED = "workflow.dispatch_posted"


def bread_held(
    quantity: str, open_quantity: str | None = None, status: str = "active", **extra: Any
) -> dict[str, Any]:
    return {
        **held(quantity, open_quantity, status),
        "id": "90000000-0000-4000-8000-000000000002",
        "stock_item_id": "91000000-0000-4000-8000-000000000002",
        "code": "B-1",
        "sku_id": BREAD,
        **extra,
    }


async def ready_order(env: Env) -> None:
    await started(env)
    await env.answer("inventory.stock_reserved", await env.last_request(), reservations=[held("50")])


def body(**quantities: str) -> dict[str, Any]:
    skus = {"nut": NUT, "bread": BREAD}
    return {
        "customer_order_id": ORDER,
        "lines": [{"order_line_id": LINES[skus[k]], "quantity": q} for k, q in quantities.items()],
        "transport": {"vehicle_number": "MH12AB1234", "distance_km": 150},
    }


def scan(env: Env, key: str) -> dict[str, str]:
    return {**env.operator, "Idempotency-Key": key}


async def test_a_dispatch_takes_the_orders_reservation_then_reserves_the_rest(env: Env) -> None:
    await ready_order(env)
    plan = {
        line["sku_code"]: line
        for line in ok(await env.get(f"/customer-orders/{ORDER}/dispatchable"))["lines"]
    }
    assert (plan["NUT"]["remaining"], plan["NUT"]["held"]) == ("50.000000", "50.000000")

    too_much = await env.post("/dispatches", body(nut="60"))
    assert (too_much.status_code, too_much.json()["code"]) == (422, "OVER_DISPATCH")

    dn = ok(await env.post("/dispatches", body(nut="30", bread="5")), 201)
    assert (dn["number"], dn["status"], dn["customer_order_number"]) == ("DN-000001", "draft", "SO-000001")
    path = f"/dispatches/{dn['id']}"

    reserving = ok(await env.post(f"{path}/reserve"), 202)
    assert reserving["status"] == "reserving"
    [from_order] = reserving["allocations"]
    assert (from_order["source"], from_order["code"], from_order["quantity"]) == ("order", "N-1", "30.000000")
    tx = await env.last_request()
    assert (tx["kind"], tx["document_type"], tx["lines"]) == (
        "reserve",
        "dispatch",
        [{"sku_id": BREAD, "strategy": "fefo", "quantity": "5.000000", "facility_id": WH1}],
    )
    bread = bread_held("5", document_type="dispatch", document_id=dn["id"])
    await env.answer("inventory.stock_reserved", tx, reservations=[bread])
    ready = ok(await env.get(path))
    assert ready["status"] == "ready"
    assert sorted((a["source"], a["code"]) for a in ready["allocations"]) == [
        ("dispatch", "B-1"),
        ("order", "N-1"),
    ]

    wrong = await env.post(
        "/scan/dispatch-pick", {"dispatch_id": dn["id"], "code": "X-9"}, scan(env, "scan-0001")
    )
    assert (wrong.json()["code"], sorted(wrong.json()["extras"]["suggested"])) == (
        "NOT_ALLOTTED",
        ["B-1", "N-1"],
    )
    picked = ok(
        await env.post(
            "/scan/dispatch-pick", {"dispatch_id": dn["id"], "code": "N-1"}, scan(env, "scan-0002")
        )
    )
    assert (picked["action"], picked["detail"]["left_to_pick"]) == ("dispatch_pick", "5.000000")

    ok(await env.post(f"{path}/dispatch"), 202)
    tx = await env.last_request()
    assert (tx["kind"], tx["customer_code"], tx["customer_order_number"]) == (
        "dispatch",
        "HOMECO",
        "SO-000001",
    )
    assert sorted((line["reservation_id"], line["quantity"]) for line in tx["lines"]) == sorted(
        [(held("1")["id"], "30.000000"), (bread["id"], "5.000000")]
    )
    await env.answer(
        "inventory.stock_dispatched",
        tx,
        movements=[
            {
                **movement(held("1")["stock_item_id"], NUT, "30", None, "passed", code="N-1"),
                "ledger_kind": "dispatch",
            },
            {
                **movement(bread["stock_item_id"], BREAD, "5", None, "passed", code="B-1"),
                "ledger_kind": "dispatch",
            },
        ],
        reservations=[held("50", "20"), {**bread, "open_quantity": "0", "status": "consumed"}],
    )
    done = ok(await env.get(path))
    assert done["status"] == "dispatched"
    assert sorted((i["code"], i["quantity"]) for i in done["items"]) == [
        ("B-1", "5.000000"),
        ("N-1", "30.000000"),
    ]
    assert {line["sku_code"]: line["dispatched_quantity"] for line in done["lines"]} == {
        "NUT": "30.000000",
        "BREAD": "5.000000",
    }
    [posted] = await env.outbox(POSTED)
    assert posted["payload"]["number"] == "DN-000001"
    assert sorted(
        (line["sku_id"], Decimal(line["quantity"])) for line in posted["payload"]["lines"]
    ) == sorted([(NUT, Decimal(30)), (BREAD, Decimal(5))])
    plan = {
        line["sku_code"]: line
        for line in ok(await env.get(f"/customer-orders/{ORDER}/dispatchable"))["lines"]
    }
    assert (plan["NUT"]["dispatched"], plan["NUT"]["remaining"], plan["NUT"]["held"]) == (
        "30.000000",
        "20.000000",
        "20.000000",
    )


async def test_a_dispatch_held_by_the_order_alone_is_ready_at_once_and_cancels_without_inventory(
    env: Env,
) -> None:
    await ready_order(env)
    dn = ok(await env.post("/dispatches", body(nut="20")), 201)
    path = f"/dispatches/{dn['id']}"
    requests = len(await env.outbox("workflow.posting_requested"))
    ready = ok(await env.post(f"{path}/reserve"))
    assert ready["status"] == "ready"
    assert len(await env.outbox("workflow.posting_requested")) == requests

    other = ok(await env.post("/dispatches", body(nut="30")), 201)
    left = await env.post("/dispatches", body(nut="1"))
    assert left.json()["code"] == "OVER_DISPATCH"
    plan = {
        line["sku_code"]: line
        for line in ok(await env.get(f"/customer-orders/{ORDER}/dispatchable"))["lines"]
    }
    assert plan["NUT"]["held"] == "30.000000"

    cancelled = ok(await env.post(f"{path}/cancel"))
    assert (cancelled["status"], cancelled["allocations"][0]["status"]) == ("cancelled", "released")
    ok(await env.post(f"/dispatches/{other['id']}/cancel"))
    listed = ok(await env.get("/dispatches", customer_order_id=ORDER))
    assert {d["status"] for d in listed["items"]} == {"cancelled"}


async def test_refused_dispatch_goes_back_to_ready_with_the_problem(env: Env) -> None:
    await ready_order(env)
    dn = ok(await env.post("/dispatches", body(nut="10")), 201)
    path = f"/dispatches/{dn['id']}"
    ok(await env.post(f"{path}/reserve"))
    ok(await env.post(f"{path}/dispatch"), 202)
    await env.reject(await env.last_request(), "QC_PENDING")
    back = ok(await env.get(path))
    assert (back["status"], back["last_error"]["code"]) == ("ready", "QC_PENDING")
    assert [(a["code"], a["status"]) for a in back["allocations"]] == [("N-1", "active")]
