"""Production insights: consumption and wastage per product over time."""

from __future__ import annotations

from .helpers import Env, ok
from .test_recipes import BREAD
from .test_wastage import issued_bread

RANGE = {"from": "2026-10-01", "to": "2026-10-10", "bucket": "day"}  # inventory's answers are on 2026-10-06


async def test_production_summary_compares_wastage_with_the_recipes(env: Env) -> None:
    issue = await issued_bread(env)
    ok(await env.put(f"/issues/{issue['id']}/wastage", {"lines": [{"line_no": 2, "wasted_quantity": "2"}]}))

    summary = ok(await env.get("/insights/production/summary", **RANGE))
    assert summary["totals"] == {
        "requests": 1,
        "products": 1,
        "materials": 2,
        "lines": 2,
        "recorded": 1,
        "over_expected": 1,
        "expected_rate": 6.47,  # FLOUR 0.1 of 2.6, NUT 1 of 11
        "actual_rate": 18.18,  # NUT 2 of 11; FLOUR has no record
    }
    assert [p["requests"] for p in summary["trend"]] == [0, 0, 0, 0, 0, 1, 0, 0, 0, 0]
    assert [(m["sku_code"], m["gap"]) for m in summary["over_plan"]] == [("NUT", 9.09)]
    assert summary["materials"] is None and summary["product"] is None

    bread = ok(await env.get("/insights/production/summary", product_id=BREAD, **RANGE))
    assert (bread["product"]["sku_code"], bread["product"]["planned"], bread["product"]["made"]) == (
        "BREAD",
        "10.000000",
        None,
    )
    assert [
        (m["sku_code"], m["issued"], m["expected"], m["actual"], m["actual_rate"]) for m in bread["materials"]
    ] == [
        ("FLOUR", "2.600000", "0.100000", None, None),
        ("NUT", "11.000000", "1.000000", "2.000000", 18.18),
    ]
    loose = ok(await env.get("/insights/production/summary", no_product="true", **RANGE))
    assert loose["totals"]["requests"] == 0 and loose["product"]["sku_code"] is None
    elsewhere = env.auth(["viewer"], scopes=["WH-02"])
    assert ok(await env.get("/insights/production/summary", elsewhere, **RANGE))["totals"]["lines"] == 0


async def test_products_are_ranked_by_requests_and_filtered(env: Env) -> None:
    issue = await issued_bread(env)
    ok(await env.put(f"/issues/{issue['id']}/wastage", {"lines": [{"line_no": 2, "wasted_quantity": "2"}]}))

    ranking = ok(await env.get("/insights/production", **RANGE))
    [row] = ranking["items"]
    assert (
        row["sku_code"], row["requests"], row["planned"], row["made"], row["materials"], row["recorded"],
        row["over_expected"], row["expected_rate"], row["actual_rate"], row["gap"], sum(row["trend"]),
    ) == ("BREAD", 1, "10.000000", "0.000000", 2, 1, 1, 6.47, 18.18, 9.09, 1)  # fmt: skip
    assert ok(await env.get("/insights/production", filter="gap:>10", **RANGE))["total"] == 0
    assert ok(await env.get("/insights/production", filter="product:bread", **RANGE))["total"] == 1
