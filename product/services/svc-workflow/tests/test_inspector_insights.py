"""QC inspector insights: decisions, rejections and waiting time per inspector."""

from __future__ import annotations

from datetime import UTC, datetime

from .helpers import ACME, BOLT, NUT, Env, ok
from .test_insights import delivered


def named(env: Env, sub: str, name: str, role: str) -> dict[str, str]:
    token = env.keys.token(roles=[role], facility_scopes=["*"], sub=sub, name=name)
    return {"Authorization": f"Bearer {token}"}


async def decided(env: Env) -> None:
    """One inspection decided by Ira, corrected by Sam and completed; one more left open."""
    today = str(datetime.now(UTC).date())
    ira = named(env, "inspector-1", "Ira Inspector", "quality_inspector")
    sam = named(env, "supervisor-2", "Sam Supervisor", "supervisor")
    await delivered(env, ACME, today, [{"sku_id": BOLT, "quantity": "10"}, {"sku_id": NUT, "quantity": "4"}])
    inspections = ok(await env.get("/inspections", status="open"))["items"]
    path = f"/inspections/{inspections[0]['id']}"
    damaged = {"line_no": 1, "passed_quantity": "8", "failed_quantity": "2", "reason_code": "damaged"}
    ok(await env.put(f"{path}/decisions", {"lines": [damaged]}, ira))
    clean = {"line_no": 1, "passed_quantity": "10", "failed_quantity": "0"}
    ok(await env.put(f"{path}/decisions", {"lines": [clean]}, sam))
    ok(await env.post(f"{path}/complete", headers=ira), 202)
    await env.answer("inventory.qc_passed", await env.last_request())
    await delivered(env, ACME, today, [{"sku_id": BOLT, "quantity": "3"}])


async def test_inspector_summary_counts_decisions_corrections_and_the_backlog(env: Env) -> None:
    await decided(env)
    summary = ok(await env.get("/insights/inspectors/summary", headers=env.supervisor))
    totals = summary["totals"]
    assert {k: totals[k] for k in ("inspectors", "decisions", "rejects", "reject_rate", "corrections",
                                   "scanned", "inspections", "completed", "open_now", "waiting_items")} == {
        "inspectors": 2, "decisions": 2, "rejects": 1, "reject_rate": 50.0, "corrections": 1, "scanned": 0.0,
        "inspections": 1, "completed": 1, "open_now": 1, "waiting_items": 1,
    }  # fmt: skip
    assert totals["wait_hours"] is not None and totals["oldest_open_hours"] is not None
    assert sum(p["decisions"] for p in summary["trend"]) == 2
    assert summary["channels"] == [{"key": "form", "decisions": 2}]
    assert summary["reasons"] == [{"key": "damaged", "decisions": 1}]

    ira = ok(await env.get("/insights/inspectors/summary", headers=env.supervisor, user_id="inspector-1"))
    assert ira["inspector"] == {"user_id": "inspector-1", "name": "Ira Inspector"}
    assert (ira["totals"]["decisions"], ira["totals"]["corrections"]) == (1, 0)
    # completed_by is the actor of inventory's answer, which the test double always names this way
    completer = ok(
        await env.get("/insights/inspectors/summary", headers=env.supervisor, user_id="user-from-request")
    )
    assert (completer["totals"]["completed"], completer["totals"]["decisions"]) == (1, 0)

    for role in ("viewer", "quality_inspector", "operator"):
        refused = await env.get("/insights/inspectors/summary", headers=env.auth([role]))
        assert refused.status_code == 403


async def test_inspectors_are_ranked_with_their_names(env: Env) -> None:
    await decided(env)
    ranking = ok(await env.get("/insights/inspectors", headers=env.supervisor))
    assert [(r["user_id"], r["name"], r["decisions"], r["rejects"], r["corrections"], r["active_days"],
             sum(r["trend"])) for r in ranking["items"]] == [
        ("inspector-1", "Ira Inspector", 1, 1, 0, 1, 1),
        ("supervisor-2", "Sam Supervisor", 1, 0, 1, 1, 1),
    ]  # fmt: skip
    sam = ok(await env.get("/insights/inspectors", headers=env.supervisor, filter="inspector:sam"))
    assert [r["user_id"] for r in sam["items"]] == ["supervisor-2"]
    rejecting = ok(await env.get("/insights/inspectors", headers=env.supervisor, sort="-reject_rate"))
    assert rejecting["items"][0]["user_id"] == "inspector-1"
