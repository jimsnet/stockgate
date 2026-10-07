"""Stock issues: submit, approve (inventory reserves), fulfill (inventory consumes), cancel (releases)."""

from __future__ import annotations

import uuid
from typing import Any

from .helpers import BOLT, MAIN, NUT, WH1, WH1_A, Env, movement, ok

ITEM = str(uuid.uuid4())


def reservation(
    quantity: str, open_quantity: str | None = None, status: str = "active", facility_id: str = WH1
) -> dict[str, Any]:
    return {
        "id": "50000000-0000-4000-8000-000000000001",
        "stock_item_id": ITEM,
        "code": "L-20261006-001",
        "sku_id": NUT,
        "facility_id": facility_id,
        "store_id": MAIN,
        "quantity": quantity,
        "open_quantity": open_quantity or quantity,
        "status": status,
        "document_type": "stock_issue",
        "document_id": "x",
        "expiry_date": None,
    }


async def approved_issue(env: Env) -> dict[str, Any]:
    issue = ok(
        await env.post(
            "/issues",
            {"facility_id": WH1, "cost_center": "CC-7", "lines": [{"sku_id": NUT, "quantity": "3"}]},
        ),
        201,
    )
    ok(await env.post(f"/issues/{issue['id']}/submit"))
    ok(await env.post(f"/issues/{issue['id']}/approve", headers=env.supervisor), 202)
    await env.answer("inventory.stock_reserved", await env.last_request(), reservations=[reservation("3")])
    return ok(await env.get(f"/issues/{issue['id']}"))


async def test_issue_is_reserved_on_approval_and_consumed_on_fulfilment(env: Env) -> None:
    issue = ok(
        await env.post(
            "/issues",
            {"facility_id": WH1, "cost_center": "CC-7", "lines": [{"sku_id": NUT, "quantity": "3"}]},
        ),
        201,
    )
    assert issue["number"] == "IS-000001"
    assert (await env.post(f"/issues/{issue['id']}/approve", headers=env.supervisor)).json()[
        "code"
    ] == "INVALID_STATUS"
    ok(await env.post(f"/issues/{issue['id']}/submit"))
    assert (await env.post(f"/issues/{issue['id']}/approve")).status_code == 403
    assert (
        ok(await env.post(f"/issues/{issue['id']}/approve", headers=env.supervisor), 202)["status"]
        == "reserving"
    )
    tx = await env.last_request()
    assert tx["kind"] == "reserve"
    assert tx["lines"] == [{"sku_id": NUT, "strategy": "fefo", "quantity": "3.000000", "facility_id": WH1}]
    await env.answer("inventory.stock_reserved", tx, reservations=[reservation("3")])
    issue = ok(await env.get(f"/issues/{issue['id']}"))
    assert (issue["status"], issue["approved_by"]) == ("approved", "supervisor-1")
    assert issue["reservations"][0]["open_quantity"] == "3.000000"

    assert ok(await env.post(f"/issues/{issue['id']}/fulfill"), 202)["status"] == "fulfilling"
    tx = await env.last_request()
    assert tx["kind"] == "consumption"
    assert tx["lines"] == [
        {"stock_item_id": ITEM, "facility_id": WH1, "store_id": MAIN, "quantity": "3.000000",
         "reservation_id": reservation("3")["id"]}
    ]  # fmt: skip
    await env.answer(
        "inventory.stock_consumed",
        tx,
        movements=[movement(ITEM, NUT, "3", None, "passed")],
        reservations=[reservation("3", "0", "consumed")],
    )
    issue = ok(await env.get(f"/issues/{issue['id']}"))
    assert issue["status"] == "fulfilled"
    assert issue["lines"][0]["fulfilled_quantity"] == "3.000000"
    assert issue["reservations"][0]["status"] == "consumed"
    [consumed] = issue["consumed"]
    assert (consumed["code"], consumed["item_kind"], consumed["sku_code"], consumed["quantity"]) == (
        "L-20261006-001",
        "lot",
        "NUT",
        "3.000000",
    )
    assert consumed["stock_item_id"] == ITEM and consumed["store_id"] == MAIN
    assert consumed["location"] == [{"id": WH1, "code": "WH-01", "name": "WH-01"}]


async def test_reserved_and_issued_stock_shows_its_location_from_the_outermost_level(env: Env) -> None:
    issue = ok(
        await env.post("/issues", {"facility_id": WH1, "lines": [{"sku_id": NUT, "quantity": "3"}]}), 201
    )
    ok(await env.post(f"/issues/{issue['id']}/submit"))
    ok(await env.post(f"/issues/{issue['id']}/approve", headers=env.supervisor), 202)
    held = reservation("3", facility_id=WH1_A)
    await env.answer("inventory.stock_reserved", await env.last_request(), reservations=[held])
    issue = ok(await env.get(f"/issues/{issue['id']}"))
    chain = [{"id": WH1, "code": "WH-01", "name": "WH-01"}, {"id": WH1_A, "code": "A", "name": "A"}]
    assert issue["reservations"][0]["location"] == chain
    ok(await env.post(f"/issues/{issue['id']}/fulfill"), 202)
    await env.answer(
        "inventory.stock_consumed",
        await env.last_request(),
        movements=[movement(ITEM, NUT, "3", None, "passed", facility=WH1_A)],
        reservations=[{**held, "open_quantity": "0", "status": "consumed"}],
    )
    assert ok(await env.get(f"/issues/{issue['id']}"))["consumed"][0]["location"] == chain


async def test_cancelling_an_approved_issue_releases_its_reservations(env: Env) -> None:
    issue = await approved_issue(env)
    assert (await env.post(f"/issues/{issue['id']}/cancel")).status_code == 403
    response = await env.post(f"/issues/{issue['id']}/cancel", headers=env.supervisor)
    assert (response.status_code, response.json()["status"]) == (202, "releasing")
    tx = await env.last_request()
    assert tx == {**tx, "kind": "release", "lines": [{"reservation_id": reservation("3")["id"]}]}
    await env.reject(tx, "RESERVATION_NOT_ACTIVE")
    issue = ok(await env.get(f"/issues/{issue['id']}"))
    assert (issue["status"], issue["last_error"]["code"]) == ("approved", "RESERVATION_NOT_ACTIVE")
    ok(await env.post(f"/issues/{issue['id']}/cancel", headers=env.supervisor), 202)
    await env.answer(
        "inventory.reservation_released",
        await env.last_request(),
        reservations=[reservation("3", "0", "released")],
    )
    assert ok(await env.get(f"/issues/{issue['id']}"))["status"] == "cancelled"


async def test_a_refused_reservation_returns_the_issue_to_submitted(env: Env) -> None:
    issue = ok(
        await env.post("/issues", {"facility_id": WH1, "lines": [{"sku_id": NUT, "quantity": "3"}]}), 201
    )
    ok(await env.post(f"/issues/{issue['id']}/submit"))
    ok(await env.post(f"/issues/{issue['id']}/approve", headers=env.supervisor), 202)
    await env.reject(await env.last_request(), "INSUFFICIENT_STOCK")
    issue = ok(await env.get(f"/issues/{issue['id']}"))
    assert (issue["status"], issue["approved_by"]) == ("submitted", None)
    assert issue["last_error"]["code"] == "INSUFFICIENT_STOCK"


async def test_issue_validation(env: Env) -> None:
    twice = {
        "facility_id": WH1,
        "lines": [{"sku_id": NUT, "quantity": "1"}, {"sku_id": NUT, "quantity": "2"}],
    }
    assert (await env.post("/issues", twice)).json()["code"] == "DUPLICATE_SKU"
    empty = ok(await env.post("/issues", {"facility_id": WH1, "lines": []}), 201)
    assert (await env.post(f"/issues/{empty['id']}/submit")).json()["code"] == "NO_LINES"
    assert ok(await env.post(f"/issues/{empty['id']}/cancel"))["status"] == "cancelled"
    listed = ok(await env.get("/issues", q="IS-0000"))
    assert listed["total"] == 1 and listed["items"][0]["line_count"] == 0
    bolt = ok(
        await env.post("/issues", {"facility_id": WH1, "lines": [{"sku_id": BOLT, "quantity": "1"}]}), 201
    )
    assert bolt["lines"][0]["sku_code"] == "BOLT"
