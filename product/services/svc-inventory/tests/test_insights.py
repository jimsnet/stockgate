"""SKU insights from the ledger: movements per period, stock levels and rate of use."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from .helpers import BOLT, FLOUR, MAIN, NUT, WH1, WH2, Env

TODAY = datetime.now(UTC).date()
RANGE = {"from": str(TODAY - timedelta(days=2)), "to": str(TODAY), "bucket": "day"}


async def movements(env: Env) -> None:
    """BOLT 100 in (10 fail QC), NUT 50 in and 20 used at WH-01, NUT 10 in at WH-02, FLOUR 5 waiting for QC."""
    [bolt] = (await env.receive(BOLT, "100"))["stock_items"]
    at = {"stock_item_id": bolt["id"], "facility_id": WH1, "store_id": MAIN}
    await env.ok("qc", [{**at, "quantity": "90", "decision": "pass"}])
    await env.ok("qc", [{**at, "decision": "fail", "reason_code": "damaged"}])
    [nut] = (await env.receive(NUT, "50"))["stock_items"]
    use = {"stock_item_id": nut["id"], "facility_id": WH1, "store_id": MAIN, "quantity": "20"}
    await env.ok("consumption", [use], document_type="stock_issue", document_id=str(uuid.uuid4()))
    await env.receive(NUT, "10", facility=WH2)
    await env.receive(FLOUR, "5", expiry_date=str(TODAY + timedelta(days=10)))


async def test_the_summary_counts_movements_and_follows_one_sku_in_its_unit(env: Env) -> None:
    await movements(env)
    summary = (await env.get("/insights/skus/summary", **RANGE)).json()
    assert summary["totals"] == {
        "skus_in_stock": 3,
        "skus_moved": 3,
        "idle_skus": 0,
        "pending_qc_skus": 1,
        "expiring_soon": 1,
        "expired": 0,
        "receipts": 4,
        "consumptions": 1,
        "rejections": 1,
        "transfers": 0,
        "adjustments": 0,
    }
    assert [p["receipts"] for p in summary["trend"]] == [0, 0, 4]
    assert summary["trend"][-1]["on_hand"] is None and summary["sku"] is None

    nut = (await env.get("/insights/skus/summary", sku_id=NUT, **RANGE)).json()
    assert nut["sku"] == {"sku_id": NUT, "sku_code": "NUT", "sku_name": "Nut", "uom": "EA"}
    assert [(p["received"], p["consumed"], p["on_hand"]) for p in nut["trend"]] == [
        ("0.000000", "0.000000", "0.000000"),
        ("0.000000", "0.000000", "0.000000"),
        ("60.000000", "20.000000", "40.000000"),
    ]
    there = (await env.get("/insights/skus/summary", sku_id=NUT, facility_id=WH2, **RANGE)).json()
    assert there["trend"][-1]["on_hand"] == "10.000000"
    tomorrow = str(TODAY + timedelta(days=1))
    later = (await env.get("/insights/skus/summary", **{"from": tomorrow, "to": tomorrow})).json()
    assert (later["totals"]["skus_moved"], later["totals"]["idle_skus"]) == (0, 3)


async def test_skus_are_ranked_by_use_with_their_stock_trend(env: Env) -> None:
    await movements(env)
    ranking = (await env.get("/insights/skus", **RANGE)).json()
    rows = {r["sku_code"]: r for r in ranking["items"]}
    assert [r["sku_code"] for r in ranking["items"]] == ["NUT", "BOLT", "FLOUR"]
    nut, bolt = rows["NUT"], rows["BOLT"]
    assert (nut["on_hand"], nut["received"], nut["consumed"], nut["net_change"], nut["daily_use"]) == (
        "40.000000",
        "60.000000",
        "20.000000",
        "40.000000",
        "6.666667",
    )
    assert nut["trend"] == ["0.000000", "0.000000", "40.000000"]
    assert nut["days_of_cover"] == 6.0
    assert (bolt["available"], bolt["rejected"], bolt["reject_rate"], bolt["days_of_cover"]) == (
        "90.000000",
        "10.000000",
        10.0,
        None,
    )
    rejected = (await env.get("/insights/skus", filter="reject_rate:>0", **RANGE)).json()
    assert [r["sku_code"] for r in rejected["items"]] == ["BOLT"]
    by_code = (await env.get("/insights/skus", sort="sku", **RANGE)).json()
    assert [r["sku_code"] for r in by_code["items"]] == ["BOLT", "FLOUR", "NUT"]
    elsewhere = (await env.get("/insights/skus", env.auth(["viewer"], ["WH-02"]), **RANGE)).json()
    assert [(r["sku_code"], r["on_hand"], r["consumed"]) for r in elsewhere["items"]] == [
        ("NUT", "10.000000", "0.000000")
    ]
