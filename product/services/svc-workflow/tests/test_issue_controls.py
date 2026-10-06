"""Tenant controls on issues (approval, self-approval, reservation hold), partial fulfilment, picking by scan."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from wms_workflow.issues import EXPIRY_ACTOR, expire_due

from .helpers import NUT, WH1, Env, movement, ok
from .test_issues import ITEM, approved_issue, reservation

SECOND = "50000000-0000-4000-8000-000000000002"
DEFAULTS = {
    "require_issue_approval": True,
    "allow_self_approval": False,
    "qc_by_other_user": True,
    "reservation_hold_days": 7,
}


def second(quantity: str, open_quantity: str | None = None, status: str = "active") -> dict[str, Any]:
    return {**reservation(quantity, open_quantity, status), "id": SECOND, "code": "P-9-0001"}


async def change(env: Env, **values: Any) -> dict[str, Any]:
    current = ok(await env.get("/settings"))
    fields = {k: current[k] for k in DEFAULTS}
    return ok(await env.put("/settings", {**fields, **values}, env.admin))


async def two_reservations(env: Env) -> dict[str, Any]:
    issue = ok(
        await env.post("/issues", {"facility_id": WH1, "lines": [{"sku_id": NUT, "quantity": "5"}]}), 201
    )
    ok(await env.post(f"/issues/{issue['id']}/submit"))
    ok(await env.post(f"/issues/{issue['id']}/approve", headers=env.supervisor), 202)
    await env.answer(
        "inventory.stock_reserved", await env.last_request(), reservations=[reservation("3"), second("2")]
    )
    return ok(await env.get(f"/issues/{issue['id']}"))


async def test_settings_start_with_the_safe_defaults_and_only_admins_change_them(env: Env) -> None:
    current = await env.client.get("/api/workflow/v1/settings", headers=env.auth(["viewer"]))
    assert current.status_code == 200 and current.headers["ETag"] == '"0"'
    assert {k: current.json()[k] for k in DEFAULTS} == DEFAULTS
    assert (await env.put("/settings", DEFAULTS, env.supervisor)).status_code == 403
    assert (
        await env.put("/settings", {**DEFAULTS, "reservation_hold_days": -1}, env.admin)
    ).status_code == 422
    saved = ok(await env.put("/settings", {**DEFAULTS, "reservation_hold_days": 3}, env.admin))
    assert (saved["version"], saved["updated_by"], saved["reservation_hold_days"]) == (1, "admin-1", 3)
    stale = await env.client.put(
        "/api/workflow/v1/settings", json=DEFAULTS, headers={**env.admin, "If-Match": '"0"'}
    )
    assert stale.status_code == 412


async def test_nobody_approves_their_own_issue_unless_the_tenant_allows_it(env: Env) -> None:
    issue = ok(
        await env.post(
            "/issues", {"facility_id": WH1, "lines": [{"sku_id": NUT, "quantity": "1"}]}, env.supervisor
        ),
        201,
    )
    ok(await env.post(f"/issues/{issue['id']}/submit", headers=env.supervisor))
    own = await env.post(f"/issues/{issue['id']}/approve", headers=env.supervisor)
    assert (own.status_code, own.json()["code"]) == (403, "SELF_APPROVAL")
    await change(env, allow_self_approval=True)
    assert (
        ok(await env.post(f"/issues/{issue['id']}/approve", headers=env.supervisor), 202)["status"]
        == "reserving"
    )


async def test_without_required_approval_submitting_reserves_at_once(env: Env) -> None:
    await change(env, require_issue_approval=False, reservation_hold_days=0)
    issue = ok(
        await env.post("/issues", {"facility_id": WH1, "lines": [{"sku_id": NUT, "quantity": "3"}]}), 201
    )
    submitted = ok(await env.post(f"/issues/{issue['id']}/submit"), 202)
    assert submitted["status"] == "reserving"
    await env.reject(await env.last_request(), "INSUFFICIENT_STOCK")
    assert ok(await env.get(f"/issues/{issue['id']}"))["status"] == "draft"
    ok(await env.post(f"/issues/{issue['id']}/submit"), 202)
    await env.answer("inventory.stock_reserved", await env.last_request(), reservations=[reservation("3")])
    approved = ok(await env.get(f"/issues/{issue['id']}"))
    assert (approved["status"], approved["approved_by"], approved["reserved_until"]) == (
        "approved",
        None,
        None,
    )
    assert (await env.post(f"/issues/{issue['id']}/extend", {"days": 2}, env.supervisor)).json()[
        "code"
    ] == "NO_HOLD_LIMIT"


async def test_picked_stock_is_fulfilled_and_closing_gives_back_the_rest(env: Env) -> None:
    issue = await two_reservations(env)
    path = f"/issues/{issue['id']}"
    assert issue["reserved_until"]
    assert (await env.post(f"{path}/fulfill", {"only_picked": True})).json()["code"] == "NOTHING_PICKED"

    wrong = await env.scan("pick", {"issue_id": issue["id"], "code": "L-OTHER"})
    assert (wrong.status_code, wrong.json()["code"]) == (409, "NOT_RESERVED_FOR_ISSUE")
    assert wrong.json()["extras"]["suggested"] == ["L-20261006-001", "P-9-0001"]
    too_much = await env.scan("pick", {"issue_id": issue["id"], "code": "L-20261006-001", "quantity": "4"})
    assert too_much.json()["code"] == "PICK_TOO_LARGE"
    picked = ok(await env.scan("pick", {"issue_id": issue["id"], "code": "L-20261006-001", "quantity": "2"}))
    assert picked["detail"] == {
        "picked": [{"code": "L-20261006-001", "quantity": "2"}],
        "left_to_pick": "3.000000",
    }

    ok(await env.post(f"{path}/fulfill", {"only_picked": True}), 202)
    tx = await env.last_request()
    assert [(line["reservation_id"], line["quantity"]) for line in tx["lines"]] == [
        (reservation("3")["id"], "2.000000")
    ]
    await env.answer(
        "inventory.stock_consumed",
        tx,
        movements=[movement(ITEM, NUT, "2", None, "passed")],
        reservations=[reservation("3", "1")],
    )
    partly = ok(await env.get(path))
    assert partly["status"] == "partially_fulfilled"
    assert partly["lines"][0]["fulfilled_quantity"] == "2.000000"
    assert [r["picked_quantity"] for r in partly["reservations"]] == ["0.000000", "0.000000"]

    assert (await env.post(f"{path}/cancel", headers=env.supervisor)).json()["code"] == "INVALID_STATUS"
    ok(await env.post(f"{path}/close"), 202)
    tx = await env.last_request()
    assert tx["kind"] == "release" and len(tx["lines"]) == 2
    await env.answer(
        "inventory.reservation_released",
        tx,
        reservations=[reservation("3", "0", "released"), second("2", "0", "released")],
    )
    closed = ok(await env.get(path))
    assert (closed["status"], closed["reserved_until"]) == ("closed", None) and closed["closed_at"]


async def test_holds_can_be_extended_and_expired_holds_are_given_back(env: Env) -> None:
    issue = await approved_issue(env)
    path = f"/issues/{issue['id']}"
    before = datetime.fromisoformat(issue["reserved_until"])
    assert (await env.post(f"{path}/extend", {"days": 3})).status_code == 403
    assert (await env.post(f"{path}/extend", {"days": 91}, env.supervisor)).status_code == 422
    extended = ok(await env.post(f"{path}/extend", {"days": 3}, env.supervisor))
    assert datetime.fromisoformat(extended["reserved_until"]) - before == timedelta(days=3)

    async with env.db.session() as session:
        assert await expire_due(session) == 0
    past = datetime.now(UTC) - timedelta(minutes=1)
    await env.rows("UPDATE workflow.issues SET reserved_until = :p RETURNING id", p=past)
    async with env.db.session() as session:
        assert await expire_due(session) == 1
    tx = await env.last_request()
    assert tx["kind"] == "release"
    releasing = await env.rows("SELECT status, updated_by FROM workflow.issues")
    assert releasing == [{"status": "releasing", "updated_by": EXPIRY_ACTOR}]
    async with env.db.session() as session:
        assert await expire_due(session) == 0  # already releasing
    await env.answer("inventory.reservation_released", tx, reservations=[reservation("3", "0", "released")])
    expired = ok(await env.get(path))
    assert (expired["status"], expired["reserved_until"]) == ("expired", None) and expired["closed_at"]
