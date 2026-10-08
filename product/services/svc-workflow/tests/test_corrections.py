"""Stock corrections: draft, submit, approval (not your own), posting as one inventory adjustment."""

from __future__ import annotations

import uuid
from typing import Any

from .helpers import BOLT, MAIN, NUT, WH1, WH1_A, WH2, Env, ok

LOT = str(uuid.uuid4())
UNIT = str(uuid.uuid4())


def line(expected: str = "5", counted: str = "3", **extra: Any) -> dict[str, Any]:
    return {
        "stock_item_id": extra.pop("stock_item_id", LOT),
        "code": extra.pop("code", "L-20261006-001"),
        "sku_id": extra.pop("sku_id", NUT),
        "facility_id": extra.pop("facility_id", WH1_A),
        "store_id": MAIN,
        "qc_status": "passed",
        "expected": expected,
        "counted": counted,
        **extra,
    }


def body(*lines: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"facility_id": WH1, "reason_code": "count_difference", "lines": list(lines or [line()]), **extra}


async def test_a_counted_difference_is_approved_and_posted_as_one_adjustment(env: Env) -> None:
    draft = ok(
        await env.post("/corrections", body(line(), line("2", "4", stock_item_id=UNIT, code="L-2"))), 201
    )
    assert (draft["number"], draft["status"], draft["line_count"]) == ("SC-000001", "draft", 2)
    assert (draft["increase_lines"], draft["decrease_lines"]) == (1, 1)
    assert [x["delta"] for x in draft["lines"]] == ["-2.000000", "2.000000"]
    path = f"/corrections/{draft['id']}"

    submitted = ok(await env.post(f"{path}/submit"))
    assert submitted["status"] == "submitted" and submitted["submitted_at"] is not None
    assert (await env.post(f"{path}/approve")).status_code == 403  # operators do not approve
    approved = ok(await env.post(f"{path}/approve", headers=env.supervisor), 202)
    assert (approved["status"], approved["approved_by"]) == ("posting", "supervisor-1")
    tx = await env.last_request()
    assert (tx["kind"], tx["document_type"], tx["reason"]) == (
        "adjustment", "stock_correction", "SC-000001 count_difference"
    )  # fmt: skip
    assert tx["lines"][0] == {
        "stock_item_id": LOT, "facility_id": WH1_A, "store_id": MAIN, "qc_status": "passed",
        "delta": "-2.000000", "expected": "5.000000",
    }  # fmt: skip

    await env.answer("inventory.adjusted", tx)
    posted = ok(await env.get(path))
    assert posted["status"] == "posted" and posted["posted_at"] is not None
    assert (await env.post(f"{path}/cancel")).json()["code"] == "INVALID_STATUS"
    listed = ok(await env.get("/corrections", status="posted"))
    assert [c["number"] for c in listed["items"]] == ["SC-000001"]


async def test_inventory_refusal_returns_the_correction_for_a_recount(env: Env) -> None:
    draft = ok(await env.post("/corrections", body()), 201)
    path = f"/corrections/{draft['id']}"
    ok(await env.post(f"{path}/submit"))
    ok(await env.post(f"{path}/approve", headers=env.supervisor), 202)
    await env.reject(await env.last_request(), "STOCK_CHANGED")
    back = ok(await env.get(path))
    assert (back["status"], back["last_error"]["code"], back["approved_by"]) == (
        "submitted", "STOCK_CHANGED", None
    )  # fmt: skip
    assert (await env.post(f"{path}/withdraw", headers=env.supervisor)).json()["code"] == "NOT_AUTHOR"
    assert ok(await env.post(f"{path}/withdraw"))["status"] == "draft"
    fixed = ok(await env.put(path, body(line("4", "3"))))
    assert (fixed["lines"][0]["expected"], fixed["last_error"]) == ("4.000000", None)


async def test_approvers_do_not_approve_their_own_and_may_reject(env: Env) -> None:
    own = ok(await env.post("/corrections", body(), headers=env.supervisor), 201)
    ok(await env.post(f"/corrections/{own['id']}/submit", headers=env.supervisor))
    refused = await env.post(f"/corrections/{own['id']}/approve", headers=env.supervisor)
    assert (refused.status_code, refused.json()["code"]) == (403, "SELF_APPROVAL")

    rejected = ok(await env.post(f"/corrections/{own['id']}/reject", {"note": "Count again"}, env.admin))
    assert (rejected["status"], rejected["review_note"], rejected["rejected_by"]) == (
        "rejected", "Count again", "admin-1"
    )  # fmt: skip


async def test_drafts_are_checked(env: Env) -> None:
    unchanged = ok(await env.post("/corrections", body(line("5", "5"))), 201)
    assert (await env.post(f"/corrections/{unchanged['id']}/submit")).json()["code"] == "NO_CHANGE"
    empty = ok(await env.post("/corrections", body(lines=[])), 201)
    assert (await env.post(f"/corrections/{empty['id']}/submit")).json()["code"] == "NO_LINES"

    outside = await env.post("/corrections", body(line(facility_id=WH2)))
    assert outside.json()["code"] == "OUTSIDE_FACILITY"
    twice = await env.post("/corrections", body(line(), line("5", "1")))
    assert twice.status_code == 422
    other = await env.post("/corrections", body(reason_code="other"))
    assert other.status_code == 422
    decimals = await env.post("/corrections", body(line(counted="2.5", sku_id=BOLT)))
    assert decimals.json()["code"] == "QUANTITY_PRECISION"


async def test_corrections_follow_facility_scope(env: Env) -> None:
    ok(await env.post("/corrections", body()), 201)
    elsewhere = env.auth(["operator"], ["WH-02"], sub="operator-2")
    assert ok(await env.get("/corrections", headers=elsewhere))["total"] == 0
    assert (await env.post("/corrections", body(), headers=elsewhere)).status_code == 403
    viewer = env.auth(["viewer"])
    assert ok(await env.get("/corrections", headers=viewer))["total"] == 1
    assert (await env.post("/corrections", body(), headers=viewer)).status_code == 403
