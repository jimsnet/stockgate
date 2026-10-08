"""Actual wastage recorded on issued lines, and the report comparing it with the recipe's expectation."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from .helpers import FLOUR, MAIN, NUT, OCCURRED, WH1, Env, movement, ok
from .test_recipes import BREAD, products, recipe


def held(issue_id: str, sku_id: str, code: str, quantity: str) -> dict[str, object]:
    return {"id": str(uuid.uuid4()), "stock_item_id": str(uuid.uuid4()), "code": code, "sku_id": sku_id,
            "facility_id": WH1, "store_id": MAIN, "quantity": quantity, "open_quantity": quantity,
            "status": "active", "document_type": "stock_issue", "document_id": issue_id,
            "expiry_date": None}  # fmt: skip


async def issued_bread(env: Env) -> dict[str, object]:
    """A production issue for 10 BREAD (FLOUR 2.6 with 0.1 wastage, NUT 11 with 1), fully issued."""
    await products(env)
    ok(await env.post("/recipes", recipe(), env.supervisor), 201)
    issue = ok(
        await env.post("/issues", {"facility_id": WH1, "produce": {"sku_id": BREAD, "quantity": "10"}}), 201
    )
    path = f"/issues/{issue['id']}"
    ok(await env.post(f"{path}/submit"))
    ok(await env.post(f"{path}/approve", headers=env.supervisor), 202)
    flour, nut = held(issue["id"], FLOUR, "F-1", "2.6"), held(issue["id"], NUT, "N-1", "11")
    await env.answer("inventory.stock_reserved", await env.last_request(), reservations=[flour, nut])
    early = await env.put(f"{path}/wastage", {"lines": [{"line_no": 2, "wasted_quantity": "1"}]})
    assert early.json()["code"] == "INVALID_STATUS"
    ok(await env.post(f"{path}/fulfill"), 202)
    await env.answer(
        "inventory.stock_consumed",
        await env.last_request(),
        movements=[
            movement(flour["stock_item_id"], FLOUR, "2.6", None, "passed", code="F-1"),
            movement(nut["stock_item_id"], NUT, "11", None, "passed", code="N-1"),
        ],
        reservations=[{**r, "open_quantity": "0", "status": "consumed"} for r in (flour, nut)],
    )
    done = ok(await env.get(path))
    assert done["status"] == "fulfilled"
    return done


async def test_actual_wastage_is_recorded_per_issued_line(env: Env) -> None:
    issue = await issued_bread(env)
    path = f"/issues/{issue['id']}/wastage"
    assert [line["wasted_quantity"] for line in issue["lines"]] == [None, None]

    def code(response: object) -> str:
        return str(response.json()["code"])  # type: ignore[attr-defined]

    assert (
        code(await env.put(path, {"lines": [{"line_no": 2, "wasted_quantity": "12"}]})) == "WASTAGE_TOO_LARGE"
    )
    assert code(await env.put(path, {"lines": [{"line_no": 2, "wasted_quantity": "1.5"}]})) == (
        "QUANTITY_PRECISION"
    )
    assert code(await env.put(path, {"lines": [{"line_no": 9, "wasted_quantity": "1"}]})) == "UNKNOWN_LINE"
    twice = [{"line_no": 2, "wasted_quantity": "1"}, {"line_no": 2, "wasted_quantity": "2"}]
    assert code(await env.put(path, {"lines": twice})) == "UNKNOWN_LINE"

    first = ok(await env.put(path, {"lines": [{"line_no": 2, "wasted_quantity": "3", "notes": "spilt"}]}))
    corrected = ok(await env.put(path, {"lines": [{"line_no": 2, "wasted_quantity": "2"}]}))
    assert corrected["version"] == first["version"] + 1
    flour, nut = corrected["lines"]
    assert (flour["wasted_quantity"], nut["wasted_quantity"], nut["wastage_notes"]) == (
        None,
        "2.000000",
        None,
    )
    assert nut["wastage_recorded_by"] is not None and nut["wastage_recorded_at"] is not None


async def test_the_report_compares_expected_and_actual_wastage(env: Env) -> None:
    issue = await issued_bread(env)
    ok(await env.put(f"/issues/{issue['id']}/wastage", {"lines": [{"line_no": 2, "wasted_quantity": "2"}]}))

    by_material = ok(await env.get("/reports/wastage"))
    assert [
        (
            r["material"],
            r["uom"],
            r["issued"],
            r["expected"],
            r["actual"],
            r["variance"],
            r["rate"],
            r["unrecorded"],
        )
        for r in by_material["items"]
    ] == [
        ("FLOUR", "KG", "2.600000", "0.100000", None, None, None, 1),
        ("NUT", "EA", "11.000000", "1.000000", "2.000000", "1.000000", 18.18, 0),
    ]
    assert by_material["items"][1]["expected_rate"] == 9.09

    ranked = ok(await env.get("/reports/wastage", sort="-issued"))
    assert [r["material"] for r in ranked["items"]] == ["NUT", "FLOUR"]
    missing = ok(await env.get("/reports/wastage", filter="unrecorded:>0"))
    assert [r["material"] for r in missing["items"]] == ["FLOUR"]

    by_product = ok(await env.get("/reports/wastage", group="product"))
    assert {(r["product"], r["material"], r["requests"]) for r in by_product["items"]} == {
        ("BREAD", "FLOUR", 1),
        ("BREAD", "NUT", 1),
    }

    over = ok(await env.get("/reports/wastage", group="line", filter="variance:>0"))
    [line] = over["items"]
    assert (line["number"], line["line_no"], line["material"], line["product"], line["facility"]) == (
        issue["number"],
        2,
        "NUT",
        "BREAD",
        "WH-01",
    )

    issued_on = datetime.fromisoformat(OCCURRED).date()
    assert ok(await env.get("/reports/wastage", **{"from": str(issued_on - timedelta(days=1))}))["total"] == 2
    assert ok(await env.get("/reports/wastage", **{"from": str(issued_on + timedelta(days=1))}))["total"] == 0
    bad = await env.get("/reports/wastage", filter="nonsense:1")
    assert (bad.status_code, bad.json()["code"]) == (422, "FILTER_INVALID")
