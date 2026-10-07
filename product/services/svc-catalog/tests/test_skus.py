"""SKU master and units of measure against a real PostgreSQL."""

from __future__ import annotations

from typing import Any

from helpers import Env


async def sku(env: Env, code: str, mode: str = "lot_quantity", **extra: Any) -> dict[str, Any]:
    body = {"sku_code": code, "name": f"{code} item", "tracking_mode": mode, "base_uom_code": "EA", **extra}
    response = await env.post("/skus", body)
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_policy_defaults(env: Env) -> None:
    bolts = await sku(env, "bolt-m8")
    assert bolts["sku_code"] == "BOLT-M8"
    assert (bolts["requires_qc"], bolts["re_qc_on_transfer"], bolts["serialize_on"]) == (True, False, None)
    assert bolts["base_uom_code"] == "EA"
    router = await sku(env, "RTR-900", "serialized_item", default_block_size=10)
    assert router["serialize_on"] == "receive"
    meds = await sku(env, "MED-1", "expiry_group", shelf_life_days=365, base_uom_code="box")
    assert meds["base_uom_code"] == "BOX"


async def test_lists_sort_and_filter_by_column(env: Env) -> None:
    await sku(env, "AAA", name="Zinc washer")
    await sku(env, "BBB", "serialized_item", name="Alpha router")

    async def codes(**params: Any) -> list[str]:
        response = await env.get("/skus", **params)
        assert response.status_code == 200, response.text
        return [s["sku_code"] for s in response.json()["items"]]

    assert await codes(sort="-code") == ["BBB", "AAA"]
    assert await codes(sort="name") == ["BBB", "AAA"]
    assert await codes(filter=["name:zinc"]) == ["AAA"]
    assert await codes(filter=["mode:serialized_item", "status:active"]) == ["BBB"]
    assert await codes(filter=["qc:true", "uom:ea"], sort="code") == ["AAA", "BBB"]
    assert (await env.get("/skus", filter=["nope:x"])).json()["code"] == "FILTER_INVALID"
    assert (await env.get("/skus", sort="-nope")).json()["code"] == "SORT_INVALID"
    for path in ("/uoms", "/departments", "/store-kinds", "/stores", "/suppliers"):
        response = await env.get(path, sort="-status", filter=["code:zz-none"])
        assert (response.status_code, response.json()["total"]) == (200, 0), path


async def test_policy_combinations_are_validated(env: Env) -> None:
    base = {"name": "x", "base_uom_code": "EA"}
    bad = [
        {"sku_code": "A", "tracking_mode": "lot_quantity", "serialize_on": "demand"},
        {"sku_code": "B", "tracking_mode": "lot_quantity", "default_block_size": 10},
        {"sku_code": "C", "tracking_mode": "serialized_item", "default_block_size": 1},
        {"sku_code": "D", "tracking_mode": "expiry_group", "shelf_life_days": 0},
        {"sku_code": "E F", "tracking_mode": "lot_quantity"},
    ]
    for body in bad:
        response = await env.post("/skus", {**base, **body})
        assert response.status_code == 422, body
    response = await env.post(
        "/skus", {**base, "sku_code": "G", "tracking_mode": "lot_quantity", "base_uom_code": "XX"}
    )
    assert response.json()["code"] == "UOM_NOT_FOUND"


async def test_identity_fields_are_immutable(env: Env) -> None:
    item = await sku(env, "BOLT-M8")
    for body in ({"tracking_mode": "serialized_item"}, {"sku_code": "NEW"}, {"base_uom_code": "KG"}):
        assert (await env.patch(f"/skus/{item['id']}", body)).status_code == 422


async def test_patch_rules(env: Env) -> None:
    bolts = await sku(env, "BOLT-M8", category="Fasteners", description="M8 bolts")
    response = await env.patch(f"/skus/{bolts['id']}", {"serialize_on": "demand"})
    assert response.json()["code"] == "SERIALIZE_ON_NOT_APPLICABLE"
    response = await env.patch(f"/skus/{bolts['id']}", {"default_block_size": 20})
    assert response.json()["code"] == "BLOCK_SIZE_NOT_APPLICABLE"
    cleared = await env.patch(
        f"/skus/{bolts['id']}", {"category": None, "description": "", "requires_qc": False}
    )
    body = cleared.json()
    assert (body["category"], body["description"], body["requires_qc"], body["version"]) == (
        None,
        None,
        False,
        2,
    )

    router = await sku(env, "RTR-900", "serialized_item")
    on_demand = await env.patch(
        f"/skus/{router['id']}", {"serialize_on": "demand", "re_qc_on_transfer": True}
    )
    assert on_demand.json()["serialize_on"] == "demand"
    assert (await env.patch(f"/skus/{router['id']}", {"serialize_on": None})).json()[
        "code"
    ] == "NULL_NOT_ALLOWED"


async def test_gtin_is_normalised_unique_and_searchable(env: Env) -> None:
    ean13 = "4006381333931"
    pens = await sku(env, "PEN-1", gtin=ean13)
    assert pens["gtin"] == "0" + ean13, "stored as 14 digits"
    assert (await env.get("/skus", gtin=ean13)).json()["items"][0]["id"] == pens["id"]
    assert (await env.get("/skus", gtin="0" + ean13)).json()["total"] == 1
    assert (await env.get("/skus", q="06381333")).json()["total"] == 1

    base = {"sku_code": "X", "name": "x", "tracking_mode": "lot_quantity", "base_uom_code": "EA"}
    for bad in ("4006381333932", "12345", "40063813339a1"):
        assert (await env.post("/skus", {**base, "gtin": bad})).status_code == 422, bad
    other = await sku(env, "PEN-2")
    taken = await env.patch(f"/skus/{other['id']}", {"gtin": "0" + ean13})
    assert (taken.status_code, taken.json()["code"], taken.json()["extras"]["sku_code"]) == (
        409,
        "GTIN_TAKEN",
        "PEN-1",
    )
    cleared = await env.patch(f"/skus/{pens['id']}", {"gtin": None})
    assert cleared.json()["gtin"] is None
    assert (await env.patch(f"/skus/{other['id']}", {"gtin": ean13})).json()["gtin"] == "0" + ean13


async def test_item_type_defaults_to_raw_material_and_filters(env: Env) -> None:
    resin = await sku(env, "RESIN")
    assert resin["item_type"] == "raw_material"
    await sku(env, "GRANULE", item_type="semi_finished")
    bottle = await sku(env, "BOTTLE", item_type="finished")
    body = {"sku_code": "Y", "name": "y", "tracking_mode": "lot_quantity", "base_uom_code": "EA"}
    assert (await env.post("/skus", {**body, "item_type": "scrap"})).status_code == 422
    made = (await env.get("/skus", item_type=["semi_finished", "finished"])).json()
    assert [s["sku_code"] for s in made["items"]] == ["BOTTLE", "GRANULE"]
    changed = await env.patch(f"/skus/{bottle['id']}", {"item_type": "semi_finished"})
    assert changed.json()["item_type"] == "semi_finished"
    assert (await env.get("/skus", item_type="finished")).json()["total"] == 0


async def test_supervisors_maintain_items_operators_only_read(env: Env) -> None:
    body = {"sku_code": "X1", "name": "x", "tracking_mode": "lot_quantity", "base_uom_code": "EA"}
    assert (await env.post("/skus", body, env.auth(["supervisor"]))).status_code == 201
    assert (await env.post("/skus", {**body, "sku_code": "X2"}, env.auth(["operator"]))).status_code == 403
    assert (await env.get("/skus", env.auth(["operator"]))).json()["total"] == 1


async def test_listing_search_filters_and_categories(env: Env) -> None:
    await sku(env, "BOLT-M8", category="Fasteners")
    await sku(env, "NUT-M8", category="Fasteners")
    await sku(env, "RTR-900", "serialized_item", category="Network")
    assert (await env.get("/skus", q="m8")).json()["total"] == 2
    assert (await env.get("/skus", tracking_mode="serialized_item")).json()["items"][0][
        "sku_code"
    ] == "RTR-900"
    assert (await env.get("/skus", category="Network")).json()["total"] == 1
    assert (await env.get("/skus/categories")).json() == ["Fasteners", "Network"]
    page = (await env.get("/skus", limit=2, offset=2)).json()
    assert (page["total"], len(page["items"]), page["items"][0]["sku_code"]) == (3, 1, "RTR-900")
    assert (
        await env.post(
            "/skus",
            {"sku_code": "bolt-m8", "name": "x", "tracking_mode": "lot_quantity", "base_uom_code": "EA"},
        )
    ).json()["code"] == "SKU_CODE_TAKEN"


async def test_unit_in_use_cannot_be_deactivated(env: Env) -> None:
    uoms = {u["code"]: u for u in (await env.get("/uoms")).json()["items"]}
    item = await sku(env, "BOLT-M8")
    response = await env.patch(f"/uoms/{uoms['EA']['id']}", {"status": "inactive"})
    assert response.json()["code"] == "UOM_IN_USE"
    await env.patch(f"/skus/{item['id']}", {"status": "inactive"})
    assert (await env.patch(f"/uoms/{uoms['EA']['id']}", {"status": "inactive"})).status_code == 200
    response = await env.post(
        "/skus", {"sku_code": "N", "name": "x", "tracking_mode": "lot_quantity", "base_uom_code": "EA"}
    )
    assert response.json()["code"] == "UOM_INACTIVE"


async def test_units_create_and_immutable_decimals(env: Env) -> None:
    created = await env.post("/uoms", {"code": "dozen", "name": "Dozen"})
    assert created.status_code == 201 and created.json()["code"] == "DOZEN"
    assert (await env.post("/uoms", {"code": "DOZEN", "name": "x"})).json()["code"] == "UOM_CODE_TAKEN"
    assert (await env.patch(f"/uoms/{created.json()['id']}", {"decimal_places": 2})).status_code == 422
    assert (await env.post("/uoms", {"code": "T", "name": "Tonne", "decimal_places": 7})).status_code == 422
