"""QC controls: someone else decides, deciding the rest in bulk with a count check, paging, audit, scanning."""

from __future__ import annotations

import uuid
from typing import Any

from .helpers import BOLT, Env, movement, ok
from .test_issue_controls import change
from .test_receipts import draft

ITEMS = [str(uuid.uuid4()) for _ in range(4)]
CODES = ["L-1", "P-5-0001", "P-5-0002", "P-55-0001"]  # P-55 must not match a scan of pack P-5


async def open_inspection(env: Env) -> dict[str, Any]:
    receipt = await draft(env)
    ok(await env.post(f"/receipts/{receipt['id']}/post"), 202)
    movements = [
        movement(item, BOLT, "5", "pending", code=code) for item, code in zip(ITEMS, CODES, strict=True)
    ]
    await env.answer("inventory.stock_received", await env.last_request(), movements=movements)
    inspection_id = ok(await env.get(f"/receipts/{receipt['id']}"))["inspection_id"]
    return ok(await env.get(f"/inspections/{inspection_id}"))


async def test_the_person_who_posted_the_stock_cannot_decide_on_it_unless_allowed(env: Env) -> None:
    inspection = await open_inspection(env)
    assert inspection["source_actor"] == "user-from-request"
    poster = env.auth(["quality_inspector"], sub="user-from-request")
    pass_all = {"decision": "pass", "expected_count": 4}
    refused = await env.post(f"/inspections/{inspection['id']}/decide-remaining", pass_all, poster)
    assert (refused.status_code, refused.json()["code"]) == (403, "QC_BY_OTHER_USER")
    await change(env, qc_by_other_user=False)
    assert (
        ok(await env.post(f"/inspections/{inspection['id']}/decide-remaining", pass_all, poster))[
            "decided_count"
        ]
        == 4
    )


async def test_deciding_the_rest_checks_the_count_and_everything_is_audited(env: Env) -> None:
    inspection = await open_inspection(env)
    path = f"/inspections/{inspection['id']}"
    other = {
        "lines": [{"line_no": 1, "passed_quantity": "0", "failed_quantity": "5", "reason_code": "other"}]
    }
    assert (
        await env.put(f"{path}/decisions", other, env.inspector)
    ).status_code == 422  # 'other' needs notes
    bad_reason = {
        "lines": [{"line_no": 1, "passed_quantity": "4", "failed_quantity": "1", "reason_code": "meh"}]
    }
    assert (await env.put(f"{path}/decisions", bad_reason, env.inspector)).status_code == 422
    one = {
        "lines": [{"line_no": 1, "passed_quantity": "4", "failed_quantity": "1", "reason_code": "damaged"}]
    }
    ok(await env.put(f"{path}/decisions", one, env.inspector))

    stale = await env.post(
        f"{path}/decide-remaining", {"decision": "pass", "expected_count": 4}, env.inspector
    )
    assert (stale.status_code, stale.json()["extras"]["undecided"]) == (409, 3)
    assert stale.json()["code"] == "UNDECIDED_COUNT_CHANGED"
    no_reason = await env.post(
        f"{path}/decide-remaining", {"decision": "fail", "expected_count": 3}, env.inspector
    )
    assert no_reason.status_code == 422
    done = ok(
        await env.post(f"{path}/decide-remaining", {"decision": "pass", "expected_count": 3}, env.inspector)
    )
    assert done["decided_count"] == 4
    assert {line["decided_by"] for line in done["lines"]} == {"inspector-1"}

    audit = ok(await env.get(f"{path}/decisions"))
    assert [(d["line_no"], d["via"], d["failed_quantity"]) for d in audit] == [
        (1, "form", "1.000000"),
        (2, "bulk", "0.000000"),
        (3, "bulk", "0.000000"),
        (4, "bulk", "0.000000"),
    ]
    page = ok(await env.get(f"{path}/lines", decided=True, q="P-5", limit=1))
    assert (page["total"], page["items"][0]["code"]) == (3, "P-5-0001")
    assert ok(await env.get(f"{path}/lines", decided=False))["total"] == 0
    first, *_, last = done["lines"]
    picked = ok(await env.get(f"{path}/lines", stock_item_id=[first["stock_item_id"], last["stock_item_id"]]))
    assert [line["line_no"] for line in picked["items"]] == [first["line_no"], last["line_no"]]


async def test_scanning_decides_a_line_or_a_whole_pack(env: Env) -> None:
    inspection = await open_inspection(env)
    path = f"/inspections/{inspection['id']}"
    missing = await env.scan("qc", {"code": "L-NOPE", "decision": "pass"}, headers=env.inspector)
    assert (missing.status_code, missing.json()["code"]) == (404, "NOT_IN_QC")
    assert (
        await env.scan("qc", {"code": "L-1", "decision": "pass"})
    ).status_code == 403  # operators don't QC

    broad = await env.scan(
        "qc",
        {"code": "P-5", "decision": "fail", "quantity": "1", "reason_code": "damaged"},
        headers=env.inspector,
    )
    assert broad.json()["code"] == "SCAN_TOO_BROAD"
    pack = ok(await env.scan("qc", {"code": "P-5", "decision": "pass"}, headers=env.inspector))
    assert (pack["number"], pack["detail"]) == ("QC-000001", {"line_nos": [2, 3], "undecided": 2})
    partial = ok(
        await env.scan(
            "qc",
            {"code": "L-1", "decision": "fail", "quantity": "2", "reason_code": "expired",
             "inspection_id": inspection["id"]},
            headers=env.inspector,
        )
    )  # fmt: skip
    assert partial["detail"] == {"line_nos": [1], "undecided": 1}
    line = ok(await env.get(f"{path}/lines", q="L-1"))["items"][0]
    assert (line["passed_quantity"], line["failed_quantity"], line["reason_code"]) == (
        "3.000000",
        "2.000000",
        "expired",
    )
    too_much = await env.scan(
        "qc",
        {"code": "P-55-0001", "decision": "fail", "quantity": "6", "reason_code": "damaged"},
        headers=env.inspector,
    )
    assert too_much.json()["code"] == "QUANTITY_TOO_LARGE"
    assert {d["via"] for d in ok(await env.get(f"{path}/decisions"))} == {"scan"}
    log = ok(await env.get("/scan/log", document_type="quality_inspection", document_id=inspection["id"]))
    assert [e["code"] for e in log] == ["L-1", "P-5"]
