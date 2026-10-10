"""Which status changes queue an e-mail (``notification.notify``) and to whom."""

from __future__ import annotations

import uuid
from typing import Any

from .helpers import ACME, ARCHIVE, BOLT, MAIN, NUT, WH1, WH1_A, Env, movement, ok
from .test_corrections import body as correction
from .test_issues import reservation
from .test_transfers import body as transfer_body

ITEM = str(uuid.uuid4())


async def mails(env: Env) -> list[dict[str, Any]]:
    return [e["payload"] for e in await env.outbox("notification.notify")]


async def topics(env: Env) -> set[str]:
    rows = await env.rows(
        "SELECT DISTINCT topic FROM workflow.outbox WHERE event_type = 'notification.notify'"
    )
    return {r["topic"] for r in rows}


async def new_issue(env: Env) -> dict[str, Any]:
    return ok(
        await env.post("/issues", {"facility_id": WH1, "lines": [{"sku_id": NUT, "quantity": "3"}]}),
        201,
    )


async def test_a_submitted_issue_mails_its_approvers_and_then_its_author(env: Env) -> None:
    issue = await new_issue(env)
    assert await mails(env) == []
    ok(await env.post(f"/issues/{issue['id']}/submit"))
    [waiting] = await mails(env)
    assert waiting["template"] == "approval_needed"
    assert waiting["audience"] == {
        "roles": ["supervisor", "tenant_admin"],
        "exclude": ["operator-1"],
        "facility_paths": ["WH-01"],
    }
    params = waiting["params"]
    assert (params["document_type"], params["number"], params["facility"]) == (
        "stock_issue", "IS-000001", "WH-01 (WH-01)"
    )  # fmt: skip
    assert params["path"] == f"/app/consumption/{issue['id']}"
    assert await topics(env) == {"wms.notification.commands"}

    ok(await env.post(f"/issues/{issue['id']}/approve", headers=env.supervisor), 202)
    await env.answer("inventory.stock_reserved", await env.last_request(), reservations=[reservation("3")])
    outcome = (await mails(env))[-1]
    assert outcome["template"] == "outcome_approved"
    assert outcome["audience"] == {"users": ["operator-1"], "facility_paths": ["WH-01"]}


async def test_an_issue_cancelled_by_someone_else_tells_the_author_but_not_their_own(env: Env) -> None:
    mine = await new_issue(env)
    ok(await env.post(f"/issues/{mine['id']}/submit"))
    ok(await env.post(f"/issues/{mine['id']}/cancel"))
    assert [m["template"] for m in await mails(env)] == ["approval_needed"]

    theirs = await new_issue(env)
    ok(await env.post(f"/issues/{theirs['id']}/submit"))
    ok(await env.post(f"/issues/{theirs['id']}/cancel", headers=env.supervisor))
    assert (await mails(env))[-1]["template"] == "outcome_cancelled"


async def test_self_approval_keeps_the_author_among_the_approvers(env: Env) -> None:
    settings = ok(await env.get("/settings"))
    fields = {k: v for k, v in settings.items() if k not in {"version", "updated_by", "updated_at"}}
    ok(await env.put("/settings", {**fields, "allow_self_approval": True}, env.admin))
    issue = await new_issue(env)
    ok(await env.post(f"/issues/{issue['id']}/submit"))
    assert (await mails(env))[0]["audience"]["exclude"] == []


async def test_switched_off_kinds_send_nothing(env: Env) -> None:
    settings = ok(await env.get("/settings"))
    assert (settings["email_approvals"], settings["email_qc"]) == (True, True)
    fields = {k: v for k, v in settings.items() if k not in {"version", "updated_by", "updated_at"}}
    saved = ok(
        await env.put("/settings", {**fields, "email_approvals": False, "email_outcomes": False}, env.admin)
    )
    assert (saved["email_approvals"], saved["email_outcomes"], saved["email_qc_failures"]) == (
        False,
        False,
        True,
    )
    issue = await new_issue(env)
    ok(await env.post(f"/issues/{issue['id']}/submit"))
    ok(await env.post(f"/issues/{issue['id']}/cancel", headers=env.supervisor))
    assert await mails(env) == []


async def test_a_transfer_needing_approval_mails_approvers_of_either_end(env: Env) -> None:
    with_reason = {**transfer_body(ARCHIVE, MAIN, to_facility_id=WH1_A), "reason": "Back into use"}
    transfer = ok(await env.post("/transfers", with_reason, env.supervisor), 201)
    ok(await env.post("/transfers", transfer_body()), 201)  # no approval needed: no mail
    [waiting] = await mails(env)
    assert waiting["template"] == "approval_needed"
    assert waiting["audience"]["facility_paths"] == ["WH-01", "WH-01.A"]
    assert waiting["audience"]["exclude"] == ["supervisor-1"]
    assert waiting["params"]["facility"] == "WH-01 (WH-01) → A (A)"

    other = env.auth(["supervisor"], sub="supervisor-2")
    ok(await env.post(f"/transfers/{transfer['id']}/approve", headers=other))
    approved = (await mails(env))[-1]
    assert (approved["template"], approved["audience"]["users"]) == ("outcome_approved", ["supervisor-1"])


async def test_a_draft_transfer_whose_new_route_needs_approval_mails_then(env: Env) -> None:
    transfer = ok(await env.post("/transfers", transfer_body(), env.supervisor), 201)
    assert await mails(env) == []
    moved = {**transfer_body(ARCHIVE, MAIN), "reason": "Back into use"}
    ok(await env.put(f"/transfers/{transfer['id']}", moved, env.supervisor))
    assert [m["template"] for m in await mails(env)] == ["approval_needed"]


async def test_corrections_mail_approvers_and_the_author_on_approval_or_rejection(env: Env) -> None:
    draft = ok(await env.post("/corrections", correction()), 201)
    ok(await env.post(f"/corrections/{draft['id']}/submit"))
    ok(await env.post(f"/corrections/{draft['id']}/reject", {"note": "Count again"}, env.supervisor))
    waiting, rejected = await mails(env)
    assert (waiting["template"], waiting["params"]["path"]) == (
        "approval_needed", f"/app/corrections/{draft['id']}"
    )  # fmt: skip
    assert (rejected["template"], rejected["params"]["note"]) == ("outcome_rejected", "Count again")

    second = ok(await env.post("/corrections", correction()), 201)
    ok(await env.post(f"/corrections/{second['id']}/submit"))
    ok(await env.post(f"/corrections/{second['id']}/approve", headers=env.supervisor), 202)
    assert (await mails(env))[-1]["template"] == "approval_needed"  # not applied yet
    await env.answer("inventory.adjusted", await env.last_request())
    assert (await mails(env))[-1]["template"] == "outcome_approved"


async def test_stock_waiting_for_qc_and_its_failures_are_mailed(env: Env) -> None:
    receipt = ok(
        await env.post(
            "/receipts",
            {"facility_id": WH1, "supplier_id": ACME, "lines": [{"sku_id": BOLT, "quantity": "10"}]},
        ),
        201,
    )
    ok(await env.post(f"/receipts/{receipt['id']}/post"), 202)
    await env.answer(
        "inventory.stock_received",
        await env.last_request(),
        movements=[movement(ITEM, BOLT, "10", "pending"), movement(str(uuid.uuid4()), NUT, "2", "passed")],
    )
    inspection_id = ok(await env.get(f"/receipts/{receipt['id']}"))["inspection_id"]
    [waiting] = await mails(env)
    assert waiting["template"] == "qc_waiting"
    assert waiting["audience"] == {
        "roles": ["quality_inspector", "supervisor"],
        "exclude": ["user-from-request"],
        "facility_paths": ["WH-01"],
    }
    assert (waiting["params"]["lines"], waiting["params"]["source_number"]) == ("1", "RC-000001")
    assert waiting["params"]["path"] == f"/app/qc/{inspection_id}"

    path = f"/inspections/{inspection_id}"
    decision = {"line_no": 1, "passed_quantity": "7", "failed_quantity": "3", "reason_code": "damaged"}
    ok(await env.put(f"{path}/decisions", {"lines": [decision]}, env.inspector))
    ok(await env.post(f"{path}/complete", headers=env.inspector), 202)
    tx = await env.last_request()
    await env.answer("inventory.qc_passed", tx)
    failed = (await mails(env))[-1]
    assert failed["template"] == "qc_failed"
    assert failed["audience"] == {"users": ["user-from-request"], "facility_paths": ["WH-01"]}
    assert (failed["params"]["failed"], failed["params"]["inspected"]) == ("1", "1")


async def test_a_clean_qc_result_sends_no_failure_mail(env: Env) -> None:
    receipt = ok(
        await env.post(
            "/receipts",
            {"facility_id": WH1, "supplier_id": ACME, "lines": [{"sku_id": BOLT, "quantity": "4"}]},
        ),
        201,
    )
    ok(await env.post(f"/receipts/{receipt['id']}/post"), 202)
    await env.answer(
        "inventory.stock_received", await env.last_request(), movements=[movement(ITEM, BOLT, "4", "pending")]
    )
    inspection_id = ok(await env.get(f"/receipts/{receipt['id']}"))["inspection_id"]
    path = f"/inspections/{inspection_id}"
    ok(
        await env.put(
            f"{path}/decisions",
            {"lines": [{"line_no": 1, "passed_quantity": "4", "failed_quantity": "0"}]},
            env.inspector,
        )
    )
    ok(await env.post(f"{path}/complete", headers=env.inspector), 202)
    await env.answer("inventory.qc_passed", await env.last_request())
    assert [m["template"] for m in await mails(env)] == ["qc_waiting"]
