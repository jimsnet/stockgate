"""Facility insights: holdings and movements per facility, one level of the tree at a time."""

from __future__ import annotations

import uuid

from .helpers import WH1, WH1_A, WH2, Env
from .test_insights import RANGE, movements


async def test_the_summary_counts_holdings_and_movements_and_ranks_the_busiest(env: Env) -> None:
    await movements(env)
    summary = (await env.get("/insights/facilities/summary", **RANGE)).json()
    assert summary["totals"] == {
        "skus": 3,
        "items": 4,
        "pending_items": 1,
        "failed_items": 1,
        "expiring_soon": 1,
        "expired": 0,
        "receipts": 4,
        "consumptions": 1,
        "rejections": 1,
        "transfers_in": 0,
        "transfers_out": 0,
        "adjustments": 0,
        "movements": 6,
    }
    assert [p["receipts"] for p in summary["trend"]] == [0, 0, 4]
    assert [(s["code"], s["movements"]) for s in summary["busiest"]] == [
        ("WH-01", [0, 0, 5]),
        ("WH-02", [0, 0, 1]),
    ]
    assert summary["focus"] is None and summary["trail"] == []

    wh1 = (await env.get("/insights/facilities/summary", focus_id=WH1, **RANGE)).json()
    assert (wh1["focus"]["code"], wh1["totals"]["receipts"], wh1["totals"]["items"]) == ("WH-01", 3, 3)
    assert [s["code"] for s in wh1["busiest"]] == []  # nothing happened in zone A
    zone = (await env.get("/insights/facilities/summary", focus_id=WH1_A, **RANGE)).json()
    assert [t["code"] for t in zone["trail"]] == ["WH-01"]
    missing = await env.get("/insights/facilities/summary", focus_id=str(uuid.uuid4()), **RANGE)
    assert (missing.status_code, missing.json()["code"]) == (404, "FACILITY_NOT_FOUND")


async def test_facilities_are_ranked_one_level_at_a_time(env: Env) -> None:
    await movements(env)
    top = (await env.get("/insights/facilities", **RANGE)).json()
    assert [
        (r["code"], r["children"], r["items"], r["movements"], r["share"], r["trend"]) for r in top["items"]
    ] == [
        ("WH-01", 1, 3, 5, 83.33, [0, 0, 5]),
        ("WH-02", 0, 1, 1, 16.67, [0, 0, 1]),
    ]
    below = (await env.get("/insights/facilities", parent_id=WH1, **RANGE)).json()
    assert [(r["code"], r["items"], r["movements"]) for r in below["items"]] == [("A", 0, 0)]
    pending = (await env.get("/insights/facilities", filter="pending_items:>0", **RANGE)).json()
    assert [r["code"] for r in pending["items"]] == ["WH-01"]
    elsewhere = (await env.get("/insights/facilities", env.auth(["viewer"], ["WH-02"]), **RANGE)).json()
    assert [r["code"] for r in elsewhere["items"]] == ["WH-02"]
    assert (await env.get("/insights/facilities", parent_id=WH2, **RANGE)).json()["total"] == 0
