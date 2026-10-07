"""Supplier insights: deliveries per period and the quality of what they brought."""

from __future__ import annotations

import uuid
from typing import Any

from .helpers import ACME, BOLT, NUT, WH1, Env, movement, ok

BETA = "50000000-0000-4000-8000-000000000003"


async def delivered(
    env: Env,
    supplier: str,
    day: str,
    lines: list[dict[str, Any]],
    decisions: list[dict[str, Any]] | None = None,
) -> None:
    """A receipt posted on ``day``; BOLT needs QC, decided with ``decisions`` (inspection completed)."""
    receipt = ok(
        await env.post("/receipts", {"facility_id": WH1, "supplier_id": supplier, "lines": lines}), 201
    )
    ok(await env.post(f"/receipts/{receipt['id']}/post"), 202)
    moved = [
        movement(str(uuid.uuid4()), line["sku_id"], line["quantity"], "pending" if line["sku_id"] == BOLT else "passed",
                 code=f"L-{uuid.uuid4().hex[:8]}")
        for line in lines
    ]  # fmt: skip
    at = f"{day}T10:00:00+00:00"
    await env.answer("inventory.stock_received", await env.last_request(), movements=moved, occurred_at=at)
    if decisions is None:
        return
    posted = ok(await env.get(f"/receipts/{receipt['id']}"))
    path = f"/inspections/{posted['inspection_id']}"
    ok(await env.put(f"{path}/decisions", {"lines": decisions}, env.inspector))
    ok(await env.post(f"{path}/complete", headers=env.inspector), 202)
    tx = await env.last_request()
    await env.answer("inventory.qc_passed", tx, occurred_at=at)
    await env.answer("inventory.qc_failed", tx, occurred_at=at)


async def deliveries(env: Env) -> None:
    await env.event(
        "catalog.supplier_created",
        {"id": BETA, "code": "BETA", "name": "Beta Ltd", "qr_profile": {"parser": "opaque"}, "status": "active",
         "version": 1},
    )  # fmt: skip
    damaged = {"line_no": 1, "passed_quantity": "8", "failed_quantity": "2", "reason_code": "damaged"}
    await delivered(
        env,
        ACME,
        "2026-09-01",
        [{"sku_id": BOLT, "quantity": "10"}, {"sku_id": NUT, "quantity": "4"}],
        [damaged],
    )
    clean = {"line_no": 1, "passed_quantity": "5", "failed_quantity": "0"}
    await delivered(env, ACME, "2026-09-10", [{"sku_id": BOLT, "quantity": "5"}], [clean])
    await delivered(env, BETA, "2026-09-10", [{"sku_id": NUT, "quantity": "3"}])


RANGE = {"from": "2026-09-01", "to": "2026-09-13", "bucket": "week"}


async def test_supplier_summary_counts_deliveries_and_quality_per_period(env: Env) -> None:
    await deliveries(env)
    summary = ok(await env.get("/insights/suppliers/summary", **RANGE))
    assert summary["totals"] == {
        "suppliers": 2,
        "receipts": 3,
        "lines": 4,
        "skus": 2,
        "inspected": 2,
        "rejected": 1,
        "pass_rate": 50.0,
    }
    assert [(p["period"], p["receipts"], p["lines"], p["inspected"], p["rejected"], p["pass_rate"])
            for p in summary["trend"]] == [
        ("2026-08-31", 1, 2, 1, 1, 0.0),
        ("2026-09-07", 2, 2, 1, 0, 100.0),
    ]  # fmt: skip
    assert summary["reasons"] == [{"reason_code": "damaged", "lines": 1}]
    assert summary["skus"] is None

    acme = ok(await env.get("/insights/suppliers/summary", supplier_id=ACME, **RANGE))
    assert acme["totals"]["receipts"] == 2
    assert [(s["sku_code"], s["uom"], s["receipts"], s["received"], s["failed"], s["reject_rate"])
            for s in acme["skus"]] == [
        ("BOLT", "EA", 2, "15.000000", "2.000000", 13.33),
        ("NUT", "EA", 1, "4.000000", "0.000000", None),
    ]  # fmt: skip

    daily = ok(
        await env.get(
            "/insights/suppliers/summary", bucket="day", **{"from": "2026-09-01", "to": "2026-09-10"}
        )
    )
    assert [p["receipts"] for p in daily["trend"]] == [1, 0, 0, 0, 0, 0, 0, 0, 0, 2]
    elsewhere = env.auth(["viewer"], scopes=["WH-02"])
    assert ok(await env.get("/insights/suppliers/summary", elsewhere, **RANGE))["totals"]["receipts"] == 0
    backwards = await env.get("/insights/suppliers/summary", **{"from": "2026-09-02", "to": "2026-09-01"})
    assert (backwards.status_code, backwards.json()["code"]) == (422, "RANGE_INVALID")


async def test_suppliers_are_ranked_with_a_trend_and_filtered_by_column(env: Env) -> None:
    await deliveries(env)
    ranking = ok(await env.get("/insights/suppliers", **RANGE))
    assert [(r["code"], r["receipts"], r["lines"], r["skus"], r["share"], r["pass_rate"], r["delivery_days"],
             r["trend"]) for r in ranking["items"]] == [
        ("ACME", 2, 3, 2, 66.67, 50.0, 9.0, [1, 1]),
        ("BETA", 1, 1, 1, 33.33, None, None, [0, 1]),
    ]  # fmt: skip
    by_name = ok(await env.get("/insights/suppliers", filter="supplier:beta", **RANGE))
    assert [r["code"] for r in by_name["items"]] == ["BETA"]
    poor = ok(await env.get("/insights/suppliers", filter="pass_rate:<60", **RANGE))
    assert [r["code"] for r in poor["items"]] == ["ACME"]
    fewest = ok(await env.get("/insights/suppliers", sort="receipts", **RANGE))
    assert [r["code"] for r in fewest["items"]] == ["BETA", "ACME"]
