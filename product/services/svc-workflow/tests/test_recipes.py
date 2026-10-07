"""Recipes and the issues raised from them: product + quantity → scaled material lines with wastage."""

from __future__ import annotations

import uuid
from typing import Any

from .helpers import BOLT, FLOUR, MAIN, NUT, PROD, WH1, Env, movement, ok, sku

BREAD = "40000000-0000-4000-8000-000000000101"  # finished, EA
DOUGH = "40000000-0000-4000-8000-000000000102"  # semi-finished, KG


async def products(env: Env) -> None:
    await env.event("catalog.sku_created", {**sku(BREAD, "BREAD", "lot_quantity"), "item_type": "finished"})
    await env.event(
        "catalog.sku_created", {**sku(DOUGH, "DOUGH", "lot_quantity", uom="KG"), "item_type": "semi_finished"}
    )


def recipe(code: str = "BREAD-STD", output: str = BREAD, **extra: Any) -> dict[str, Any]:
    return {
        "code": code,
        "name": "Standard loaf",
        "output_sku_id": output,
        "output_quantity": "10",
        "lines": [
            {"sku_id": FLOUR, "quantity": "2.5", "wastage_quantity": "0.1"},
            {"sku_id": NUT, "quantity": "10", "wastage_quantity": "1"},
        ],
        **extra,
    }


async def test_recipes_are_validated_and_one_is_active_per_product(env: Env) -> None:
    await products(env)
    assert (await env.post("/recipes", recipe(), env.operator)).status_code == 403
    created = ok(await env.post("/recipes", recipe(code="bread-std"), env.supervisor), 201)
    assert (created["code"], created["status"], created["output_sku_code"], created["line_count"]) == (
        "BREAD-STD",
        "active",
        "BREAD",
        2,
    )
    assert [(line["sku_code"], line["wastage_quantity"]) for line in created["lines"]] == [
        ("FLOUR", "0.100000"),
        ("NUT", "1.000000"),
    ]

    def code(response: Any) -> str:
        return str(response.json()["code"])

    assert code(await env.post("/recipes", recipe("R2", output=NUT), env.supervisor)) == "OUTPUT_NOT_PRODUCED"
    bad_lines = recipe("R2", lines=[{"sku_id": BREAD, "quantity": "1"}])
    assert code(await env.post("/recipes", bad_lines, env.supervisor)) == "OUTPUT_IN_LINES"
    twice = recipe("R2", lines=[{"sku_id": NUT, "quantity": "1"}, {"sku_id": NUT, "quantity": "2"}])
    assert code(await env.post("/recipes", twice, env.supervisor)) == "DUPLICATE_SKU"
    fraction = recipe("R2", lines=[{"sku_id": NUT, "quantity": "1.5"}])
    assert code(await env.post("/recipes", fraction, env.supervisor)) == "QUANTITY_PRECISION"
    assert (await env.post("/recipes", recipe("R2", lines=[]), env.supervisor)).status_code == 422
    assert code(await env.post("/recipes", recipe(), env.supervisor)) == "DUPLICATE_CODE"
    second = await env.post("/recipes", recipe("BREAD-ALT"), env.supervisor)
    assert (second.status_code, code(second), second.json()["extras"]["code"]) == (
        409,
        "ACTIVE_RECIPE_EXISTS",
        "BREAD-STD",
    )

    alt = ok(await env.post("/recipes", recipe("BREAD-ALT", status="inactive"), env.supervisor), 201)
    activate = await env.client.patch(
        f"/api/workflow/v1/recipes/{alt['id']}", json={"status": "active"}, headers=env.supervisor
    )
    assert activate.json()["code"] == "ACTIVE_RECIPE_EXISTS"
    off = await env.client.patch(
        f"/api/workflow/v1/recipes/{created['id']}", json={"status": "inactive"}, headers=env.supervisor
    )
    assert (off.json()["status"], off.json()["version"]) == ("inactive", 2)
    on = await env.client.patch(
        f"/api/workflow/v1/recipes/{alt['id']}", json={"status": "active"}, headers=env.supervisor
    )
    assert on.json()["status"] == "active"

    listed = ok(await env.get("/recipes", status="active"))
    assert [r["code"] for r in listed["items"]] == ["BREAD-ALT"]
    assert ok(await env.get("/recipes", q="bread"))["total"] == 2

    changed = ok(
        await env.put(
            f"/recipes/{created['id']}",
            recipe(name="Loaf v2", status="inactive", output=DOUGH, output_quantity="1.5",
                   lines=[{"sku_id": FLOUR, "quantity": "1.2"}]),
            env.supervisor,
        )
    )  # fmt: skip
    assert (changed["name"], changed["output_sku_code"], changed["line_count"], changed["version"]) == (
        "Loaf v2",
        "DOUGH",
        1,
        3,
    )


async def test_requirements_scale_the_active_recipe_and_round_up(env: Env) -> None:
    await products(env)
    assert ok(await env.get("/recipes/requirements", sku_id=BREAD, quantity="5"), 409)["code"] == (
        "NO_ACTIVE_RECIPE"
    )
    ok(await env.post("/recipes", recipe(), env.supervisor), 201)
    needs = ok(await env.get("/recipes/requirements", sku_id=BREAD, quantity="25"))
    assert (needs["recipe_code"], needs["output_sku_code"], needs["quantity"]) == (
        "BREAD-STD",
        "BREAD",
        "25.000000",
    )
    assert [
        (n["sku_code"], n["base_uom_code"], n["quantity"], n["wastage_quantity"], n["total_quantity"])
        for n in needs["lines"]
    ] == [
        ("FLOUR", "KG", "6.250000", "0.250000", "6.500000"),
        ("NUT", "EA", "25.000000", "3.000000", "28.000000"),  # 2.5 wasted nuts round up to 3
    ]
    fraction = await env.get("/recipes/requirements", sku_id=BREAD, quantity="2.5")
    assert fraction.json()["code"] == "QUANTITY_PRECISION"


async def test_an_issue_for_a_product_takes_its_lines_from_the_recipe(env: Env) -> None:
    await products(env)
    ok(await env.post("/recipes", recipe(), env.supervisor), 201)
    issue = ok(
        await env.post("/issues", {"facility_id": WH1, "produce": {"sku_id": BREAD, "quantity": "25"}}), 201
    )
    assert (issue["recipe_code"], issue["produce_sku_code"], issue["produce_quantity"]) == (
        "BREAD-STD",
        "BREAD",
        "25.000000",
    )
    assert [(line["sku_code"], line["quantity"], line["wastage_quantity"]) for line in issue["lines"]] == [
        ("FLOUR", "6.500000", "0.250000"),
        ("NUT", "28.000000", "3.000000"),
    ]
    listed = ok(await env.get("/issues"))["items"][0]
    assert (listed["produce_sku_code"], listed["line_count"]) == ("BREAD", 2)

    both = {"facility_id": WH1, "produce": {"sku_id": BREAD, "quantity": "1"}, "lines": [{"sku_id": BOLT, "quantity": "1"}]}  # fmt: skip
    assert (await env.post("/issues", both)).json()["code"] == "LINES_FROM_RECIPE"
    assert (
        await env.post("/issues", {"facility_id": WH1, "produce": {"sku_id": DOUGH, "quantity": "1"}})
    ).json()["code"] == "NO_ACTIVE_RECIPE"

    manual = ok(
        await env.put(
            f"/issues/{issue['id']}",
            {"facility_id": WH1, "lines": [{"sku_id": BOLT, "quantity": "4"}]},
        )
    )
    assert (manual["recipe_id"], manual["produce_sku_id"], manual["lines"][0]["wastage_quantity"]) == (
        None,
        None,
        "0.000000",
    )
    again = ok(
        await env.put(
            f"/issues/{issue['id']}", {"facility_id": WH1, "produce": {"sku_id": BREAD, "quantity": "10"}}
        )
    )
    assert [line["quantity"] for line in again["lines"]] == ["2.600000", "11.000000"]

    ok(await env.post(f"/issues/{issue['id']}/submit"))
    ok(await env.post(f"/issues/{issue['id']}/approve", headers=env.supervisor), 202)
    tx = await env.last_request()
    assert [(line["sku_id"], line["quantity"]) for line in tx["lines"]] == [
        (FLOUR, "2.600000"),
        (NUT, "11.000000"),
    ]


async def test_what_a_production_issue_made_is_received_against_it_and_inspected(env: Env) -> None:
    await products(env)
    ok(await env.post("/recipes", recipe(), env.supervisor), 201)
    issue = ok(
        await env.post("/issues", {"facility_id": WH1, "produce": {"sku_id": BREAD, "quantity": "10"}}), 201
    )
    path = f"/issues/{issue['id']}"
    early = await env.post(f"{path}/output", {"quantity": "10"})
    assert early.json()["code"] == "INVALID_STATUS"
    ok(await env.post(f"{path}/submit"))
    ok(await env.post(f"{path}/approve", headers=env.supervisor), 202)
    held = {"id": str(uuid.uuid4()), "stock_item_id": str(uuid.uuid4()), "code": "N-1", "sku_id": NUT,
            "facility_id": WH1, "store_id": MAIN, "quantity": "11", "open_quantity": "11", "status": "active",
            "document_type": "stock_issue", "document_id": issue["id"], "expiry_date": None}  # fmt: skip
    await env.answer("inventory.stock_reserved", await env.last_request(), reservations=[held])
    ok(await env.post(f"{path}/fulfill"), 202)
    tx = await env.last_request()
    assert tx["document_number"] == issue["number"]
    await env.answer(
        "inventory.stock_consumed",
        tx,
        movements=[movement(held["stock_item_id"], NUT, "11", None, "passed", code="N-1")],
        reservations=[{**held, "open_quantity": "0", "status": "consumed"}],
    )
    assert ok(await env.get(path))["status"] == "fulfilled"

    lot_on_pack = await env.post(f"{path}/output", {"quantity": "10", "lot_code": "x", "store_id": PROD})
    assert lot_on_pack.status_code == 202  # BREAD is lot-tracked: a lot code is allowed
    sent = await env.last_request()
    assert (sent["kind"], sent["document_type"], sent["document_number"]) == (
        "receipt",
        "stock_issue",
        issue["number"],
    )
    [line] = sent["lines"]
    assert (line["sku_id"], line["lot_code"], line["store_id"], "supplier_id" in line) == (
        BREAD,
        "X",
        PROD,
        False,
    )
    waiting = ok(await env.get(path))
    assert (waiting["status"], waiting["recording_output"]) == ("fulfilled", True)
    assert (await env.post(f"{path}/output", {"quantity": "1"})).json()["code"] == "OUTPUT_PENDING"
    await env.reject(sent, "LOT_MANUFACTURE_MISMATCH")
    refused = ok(await env.get(path))
    assert (refused["recording_output"], refused["last_error"]["code"]) == (False, "LOT_MANUFACTURE_MISMATCH")

    ok(await env.post(f"{path}/output", {"quantity": "10"}), 202)
    sent = await env.last_request()
    assert sent["lines"][0]["lot_code"] == issue["number"]
    made = str(uuid.uuid4())
    await env.answer(
        "inventory.stock_received",
        sent,
        movements=[{**movement(made, BREAD, "10", "pending", code=issue["number"]), "ledger_kind": "production"}],
        stock_items=[{"id": made, "kind": "lot", "code": issue["number"], "sku_id": BREAD, "pack_id": None,
                      "unit_index": None, "expiry_date": "2026-12-31"}],
    )  # fmt: skip
    done = ok(await env.get(path))
    [output] = done["outputs"]
    assert (
        output["code"],
        output["sku_code"],
        output["qc_status"],
        output["quantity"],
        output["expiry_date"],
    ) == (
        issue["number"],
        "BREAD",
        "pending",
        "10.000000",
        "2026-12-31",
    )
    assert (done["recording_output"], done["last_error"]) == (False, None)
    [inspection] = ok(await env.get("/inspections", headers=env.inspector))["items"]
    assert (inspection["source_type"], inspection["source_number"]) == ("stock_issue", issue["number"])

    plain = ok(
        await env.post("/issues", {"facility_id": WH1, "lines": [{"sku_id": NUT, "quantity": "1"}]}), 201
    )
    assert (await env.post(f"/issues/{plain['id']}/output", {"quantity": "1"})).json()[
        "code"
    ] == "NOT_PRODUCTION"
