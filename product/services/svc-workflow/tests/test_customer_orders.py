"""Customer orders: stock reserved for from-stock lines, production raised for make lines, reported back."""

from __future__ import annotations

import uuid
from typing import Any

from .helpers import FLOUR, MAIN, NUT, WH1, Env, movement, ok, sku

BREAD = "40000000-0000-4000-8000-000000000101"  # finished, recipe: 10 from flour and nuts
CAKE = "40000000-0000-4000-8000-000000000103"  # finished, recipe: 1 from 2 kg dough and a nut
DOUGH = "40000000-0000-4000-8000-000000000102"  # semi-finished, recipe: 1 kg from flour
PIE = "40000000-0000-4000-8000-000000000104"  # finished, no recipe
ORDER = "80000000-0000-4000-8000-000000000001"
CUSTOMER = "60000000-0000-4000-8000-000000000001"
LINES = {
    BREAD: "81000000-0000-4000-8000-000000000001",
    NUT: "81000000-0000-4000-8000-000000000002",
    CAKE: "81000000-0000-4000-8000-000000000003",
    PIE: "81000000-0000-4000-8000-000000000004",
}
CHANGED = "commerce.customer_order_changed"
PROGRESS = "workflow.customer_order_progress"


async def setup(env: Env) -> None:
    for sku_id, code, item_type, uom in (
        (BREAD, "BREAD", "finished", "EA"),
        (CAKE, "CAKE", "finished", "EA"),
        (DOUGH, "DOUGH", "semi_finished", "KG"),
        (PIE, "PIE", "finished", "EA"),
    ):
        await env.event(
            "catalog.sku_created", {**sku(sku_id, code, "lot_quantity", uom=uom), "item_type": item_type}
        )
    for code, output, quantity, lines in (
        ("BREAD-STD", BREAD, "10", [(FLOUR, "2.5"), (NUT, "10")]),
        ("CAKE-STD", CAKE, "1", [(DOUGH, "2"), (NUT, "1")]),
        ("DOUGH-STD", DOUGH, "1", [(FLOUR, "0.8")]),
    ):
        body = {
            "code": code,
            "name": code,
            "output_sku_id": output,
            "output_quantity": quantity,
            "lines": [{"sku_id": s, "quantity": q} for s, q in lines],
        }
        ok(await env.post("/recipes", body, env.supervisor), 201)


def order(status: str, version: int) -> dict[str, Any]:
    lines = [(BREAD, "make", "20"), (NUT, "from_stock", "50"), (CAKE, "make", "5"), (PIE, "make", "1")]
    return {
        "id": ORDER,
        "number": "SO-000001",
        "status": status,
        "customer_id": CUSTOMER,
        "customer_code": "HOMECO",
        "customer_name": "Homeco Pvt Ltd",
        "facility_id": WH1,
        "version": version,
        "lines": [
            {
                "id": LINES[s],
                "line_no": n,
                "sku_id": s,
                "mode": m,
                "quantity": q,
                "facility_id": WH1,
                "due_date": None,
            }
            for n, (s, m, q) in enumerate(lines, start=1)
        ],
    }


async def started(env: Env) -> None:
    await setup(env)
    await env.event(CHANGED, order("confirmed", 2), actor="seller-1")
    await env.event(CHANGED, order("in_progress", 3), actor="seller-1")


async def last_progress(env: Env) -> dict[str, Any]:
    events = await env.outbox(PROGRESS)
    assert events, "no progress reported"
    payload: dict[str, Any] = events[-1]["payload"]
    return payload


def by_line(progress: dict[str, Any]) -> dict[str, dict[str, Any]]:
    ids = {v: k for k, v in LINES.items()}
    return {ids[line["line_id"]]: line for line in progress["lines"]}


def held(quantity: str, open_quantity: str | None = None, status: str = "active") -> dict[str, Any]:
    return {
        "id": "90000000-0000-4000-8000-000000000001",
        "stock_item_id": "91000000-0000-4000-8000-000000000001",
        "code": "N-1",
        "sku_id": NUT,
        "facility_id": WH1,
        "store_id": MAIN,
        "quantity": quantity,
        "open_quantity": open_quantity or quantity,
        "status": status,
        "document_type": "customer_order",
        "document_id": ORDER,
        "expiry_date": None,
    }


async def test_starting_reserves_stock_and_raises_production(env: Env) -> None:
    await setup(env)
    await env.event(CHANGED, order("confirmed", 2), actor="seller-1")
    assert not await env.outbox("workflow.posting_requested")
    await env.event(CHANGED, order("in_progress", 3), actor="seller-1")

    tx = await env.last_request()
    assert (tx["kind"], tx["document_type"], tx["document_id"], tx["document_number"]) == (
        "reserve",
        "customer_order",
        ORDER,
        "SO-000001",
    )
    assert tx["lines"] == [{"sku_id": NUT, "strategy": "fefo", "quantity": "50.000000", "facility_id": WH1}]
    issues = ok(await env.get("/issues"))["items"]
    assert sorted((i["produce_sku_code"], i["produce_quantity"], i["status"]) for i in issues) == [
        ("BREAD", "20.000000", "draft"),
        ("CAKE", "5.000000", "draft"),
    ]
    assert {i["customer_order_number"] for i in issues} == {"SO-000001"}

    lines = by_line(await last_progress(env))
    assert lines[PIE]["problem"]["code"] == "NO_ACTIVE_RECIPE"
    assert [p["sku_id"] for p in lines[BREAD]["production"]] == [BREAD]
    assert lines[NUT]["reserved"] == "0"

    await env.answer("inventory.stock_reserved", tx, reservations=[held("50")])
    progress = await last_progress(env)
    assert (progress["status"], by_line(progress)[NUT]["reserved"]) == ("idle", "50.000000")
    copy = ok(await env.get(f"/customer-orders/{ORDER}"))
    assert (copy["order_status"], copy["status"], copy["reservations"][0]["code"]) == (
        "in_progress",
        "idle",
        "N-1",
    )

    # a late, older event changes nothing and starts nothing again
    await env.event(CHANGED, order("confirmed", 2), actor="seller-1")
    assert len(ok(await env.get("/issues"))["items"]) == 2
    assert ok(await env.get(f"/customer-orders/{ORDER}"))["order_status"] == "in_progress"


async def test_what_production_makes_is_reported_on_the_line(env: Env) -> None:
    await started(env)
    [bread] = [i for i in ok(await env.get("/issues"))["items"] if i["produce_sku_code"] == "BREAD"]
    path = f"/issues/{bread['id']}"
    ok(await env.post(f"{path}/submit"))
    ok(await env.post(f"{path}/approve", headers=env.supervisor), 202)
    reserved = {
        **held("22"),
        "id": str(uuid.uuid4()),
        "document_type": "stock_issue",
        "document_id": bread["id"],
    }
    await env.answer("inventory.stock_reserved", await env.last_request(), reservations=[reserved])
    ok(await env.post(f"{path}/fulfill"), 202)
    await env.answer(
        "inventory.stock_consumed",
        await env.last_request(),
        movements=[movement(reserved["stock_item_id"], NUT, "22", None, "passed", code="N-1")],
        reservations=[{**reserved, "open_quantity": "0", "status": "consumed"}],
    )
    assert by_line(await last_progress(env))[BREAD]["production"][0]["status"] == "fulfilled"
    ok(await env.post(f"{path}/output", {"quantity": "20"}), 202)
    made = str(uuid.uuid4())
    await env.answer(
        "inventory.stock_received",
        await env.last_request(),
        movements=[
            {**movement(made, BREAD, "20", "pending", code=bread["number"]), "ledger_kind": "production"}
        ],
    )
    line = by_line(await last_progress(env))[BREAD]
    assert (line["made"], line["production"][0]["made"]) == ("20.000000", "20.000000")


async def test_sub_assemblies_are_listed_and_raised(env: Env) -> None:
    await started(env)
    [needed] = ok(await env.get(f"/customer-orders/{ORDER}/sub-assemblies"))
    assert (needed["sku_code"], needed["for_sku_code"], needed["required"], needed["raised"]) == (
        "DOUGH",
        "CAKE",
        "10.000000",
        "0.000000",
    )
    wrong = {"items": [{"line_id": LINES[CAKE], "sku_id": NUT, "quantity": "1"}]}
    assert (await env.post(f"/customer-orders/{ORDER}/sub-assemblies", wrong)).json()[
        "code"
    ] == "NOT_A_SUB_ASSEMBLY"
    body = {"items": [{"line_id": LINES[CAKE], "sku_id": DOUGH, "quantity": "10"}]}
    [raised] = ok(await env.post(f"/customer-orders/{ORDER}/sub-assemblies", body), 201)
    issue = ok(await env.get(f"/issues/{raised['id']}"))
    assert (issue["produce_sku_code"], issue["customer_order_line_id"], issue["status"]) == (
        "DOUGH",
        LINES[CAKE],
        "draft",
    )
    [needed] = ok(await env.get(f"/customer-orders/{ORDER}/sub-assemblies"))
    assert needed["raised"] == "10.000000"
    cake = by_line(await last_progress(env))[CAKE]
    assert sorted(p["sku_id"] for p in cake["production"]) == sorted([CAKE, DOUGH])
    assert cake["made"] == "0"  # dough made for the cake is not cake


async def test_refused_reservation_can_be_retried_and_cancelling_gives_everything_back(env: Env) -> None:
    await started(env)
    await env.reject(await env.last_request(), "INSUFFICIENT_STOCK")
    progress = await last_progress(env)
    assert progress["error"]["code"] == "INSUFFICIENT_STOCK"
    retry = ok(await env.post(f"/customer-orders/{ORDER}/reserve"), 202)
    assert (retry["status"], retry["last_error"]) == ("reserving", None)
    tx = await env.last_request()
    await env.answer("inventory.stock_reserved", tx, reservations=[held("50")])
    nothing = await env.post(f"/customer-orders/{ORDER}/reserve")
    assert nothing.json()["code"] == "NOTHING_TO_RESERVE"

    await env.event(CHANGED, order("cancelled", 4), actor="seller-1")
    release = await env.last_request()
    assert (release["kind"], release["lines"]) == ("release", [{"reservation_id": held("50")["id"]}])
    assert {i["status"] for i in ok(await env.get("/issues"))["items"]} == {"cancelled"}
    await env.answer("inventory.reservation_released", release, reservations=[held("50", "0", "released")])
    progress = await last_progress(env)
    assert (progress["status"], by_line(progress)[NUT]["reserved"]) == ("idle", "0")
    gone = await env.post(f"/customer-orders/{ORDER}/reserve")
    assert gone.json()["code"] == "ORDER_NOT_ACTIVE"
