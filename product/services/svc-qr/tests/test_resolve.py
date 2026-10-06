"""Resolving scanned values against the projection of inventory, catalog and workflow events."""

from __future__ import annotations

from typing import Any

from .helpers import BOLT, FLOUR, G1, G2, ISSUE, LOT, MAIN, PACK, PROD, TRANSFER, WH1, WH2, Env, movement, ok


def group(item: str, code: str, index: int, expiry: str) -> dict[str, Any]:
    return {
        "id": item,
        "kind": "expiry_group",
        "code": code,
        "sku_id": FLOUR,
        "pack_id": PACK,
        "unit_index": index,
        "expiry_date": expiry,
    }


async def receive(env: Env) -> None:
    # QC of G1 arrives before the receipt (different partitions): the totals still come out right
    await env.transaction(
        "inventory.qc_passed",
        movements=[movement(G1, "P-000001-G1", "expiry_group", FLOUR, "30", "passed", "pending")],
    )
    await env.transaction(
        "inventory.stock_received",
        packs=[{"id": PACK, "code": "P-000001", "sku_id": FLOUR, "received_quantity": "50"}],
        stock_items=[
            group(G1, "P-000001-G1", 1, "2027-03-01"),
            group(G2, "P-000001-G2", 2, "2027-06-01"),
            {
                "id": LOT,
                "kind": "lot",
                "code": "L-1",
                "sku_id": BOLT,
                "pack_id": None,
                "unit_index": None,
                "expiry_date": None,
            },
        ],
        movements=[
            movement(G1, "P-000001-G1", "expiry_group", FLOUR, "30", "pending"),
            movement(G2, "P-000001-G2", "expiry_group", FLOUR, "20", "pending"),
            movement(LOT, "L-1", "lot", BOLT, "10", "passed"),
        ],
    )


def actions(resolved: dict[str, Any]) -> list[tuple[str, Any]]:
    return [(a["action"], a["number"] or a["quantity"]) for a in resolved["actions"]]


async def test_a_pack_resolves_to_its_groups_positions_and_actions(env: Env) -> None:
    await receive(env)
    pack = ok(await env.get("/resolve", value="wms://item/P-000001"))
    assert (pack["kind"], pack["code"], pack["sku"]["code"], pack["sku"]["uom"]) == (
        "pack",
        "P-000001",
        "FLOUR",
        "KG",
    )
    assert [(c["code"], c["expiry_date"], c["quantity"]) for c in pack["contents"]] == [
        ("P-000001-G1", "2027-03-01", "30.000000"),
        ("P-000001-G2", "2027-06-01", "20.000000"),
    ]
    assert [(p["store_code"], p["qc_status"], p["quantity"]) for p in pack["positions"]] == [
        ("MAIN", "passed", "30.000000"),
        ("MAIN", "pending", "20.000000"),
    ]
    assert actions(pack) == [("print_label", None)]  # operators don't QC; a pack is not added to a transfer
    inspector = ok(await env.get("/resolve", env.auth(["quality_inspector"]), value="P-000001"))
    assert actions(inspector) == [("qc", None)]

    typed = ok(await env.get("/resolve", value="  p-000001-g1 "))
    assert (typed["kind"], typed["pack_code"], typed["unit_index"]) == ("expiry_group", "P-000001", 1)
    assert actions(typed) == [("transfer_add", "30.000000"), ("print_label", None)]
    assert typed["actions"][0]["stock_item_id"] == G1 and typed["actions"][0]["qc_status"] == "passed"


async def test_reserved_stock_offers_picking_for_its_issue_within_the_callers_scope(env: Env) -> None:
    await receive(env)
    reservation = {
        "id": "90000000-0000-4000-8000-000000000001",
        "stock_item_id": G1,
        "code": "P-000001-G1",
        "sku_id": FLOUR,
        "facility_id": WH1,
        "store_id": MAIN,
        "quantity": "10",
        "open_quantity": "10",
        "status": "active",
        "document_type": "stock_issue",
        "document_id": ISSUE,
        "expiry_date": None,
    }
    await env.transaction("inventory.stock_reserved", reservations=[reservation])
    g1 = ok(await env.get("/resolve", value="P-000001-G1"))
    assert g1["documents"] == [
        {
            "relation": "reserved",
            "document_type": "stock_issue",
            "document_id": ISSUE,
            "number": None,
            "status": None,
            "quantity": "10.000000",
        }
    ]
    assert actions(g1) == [("transfer_add", "20.000000"), ("print_label", None)]  # status not known yet
    await env.document("stock_issue", ISSUE, "IS-000001", "approved")
    g1 = ok(await env.get("/resolve", value="P-000001-G1"))
    assert actions(g1) == [("pick", "IS-000001"), ("transfer_add", "20.000000"), ("print_label", None)]
    elsewhere = ok(await env.get("/resolve", env.auth(["operator"], scopes=["WH-02"]), value="P-000001-G1"))
    assert (elsewhere["positions"], elsewhere["documents"], actions(elsewhere)) == (
        [],
        [],
        [("print_label", None)],
    )

    # a consumption and a late copy of the reservation: the reservation only moves on
    consumed = {**reservation, "open_quantity": "0", "status": "consumed"}
    await env.transaction("inventory.stock_consumed", reservations=[consumed])
    await env.transaction("inventory.stock_reserved", reservations=[reservation])
    assert ok(await env.get("/resolve", value="P-000001-G1"))["documents"] == []


async def test_stock_in_transit_can_be_confirmed_at_the_destination(env: Env) -> None:
    await receive(env)
    transit = {
        "id": "91000000-0000-4000-8000-000000000001",
        "stock_item_id": LOT,
        "code": "L-1",
        "sku_id": BOLT,
        "qc_status": "passed",
        "quantity": "10",
        "from_facility_id": WH1,
        "from_store_id": MAIN,
        "to_facility_id": WH2,
        "to_store_id": PROD,
        "status": "in_transit",
        "expiry_date": None,
    }
    shipped = {
        "document_type": "transfer",
        "document_id": TRANSFER,
        "transit": [transit],
        "movements": [movement(LOT, "L-1", "lot", BOLT, "10", None, "passed")],
    }
    await env.transaction("inventory.transfer_shipped", **shipped)
    await env.document("transfer", TRANSFER, "TR-000001", "in_transit")
    at_destination = env.auth(["operator"], scopes=["WH-02"])
    lot = ok(await env.get("/resolve", at_destination, value="L-1"))
    assert lot["positions"] == []
    assert actions(lot) == [("transfer_confirm", "TR-000001"), ("print_label", None)]

    received = {
        "document_type": "transfer",
        "document_id": TRANSFER,
        "transit": [{**transit, "status": "received"}],
        "movements": [movement(LOT, "L-1", "lot", BOLT, "10", "passed", facility=WH2, store=PROD)],
    }
    await env.transaction("inventory.transfer_received", **received)
    await env.transaction("inventory.transfer_shipped", **{**shipped, "movements": []})  # redelivered copy
    lot = ok(await env.get("/resolve", at_destination, value="L-1"))
    assert lot["documents"] == []
    assert [(p["facility_code"], p["store_code"], p["quantity"]) for p in lot["positions"]] == [
        ("WH-02", "PROD", "10.000000")
    ]


async def test_skus_places_and_unknown_values(env: Env) -> None:
    await receive(env)
    bolt = ok(await env.get("/resolve", value="wms://sku/BOLT"))
    assert (bolt["kind"], bolt["sku"]["name"], bolt["positions"][0]["quantity"]) == (
        "sku",
        "Bolt",
        "10.000000",
    )
    site = ok(await env.get("/resolve", value="other-scheme://facility/WH-01"))
    assert (site["kind"], site["name"], site["id"]) == ("facility", "Site WH-01", WH1)
    assert ok(await env.get("/resolve", value="MAIN"))["kind"] == "store"
    missing = await env.get("/resolve", value="L-404")
    assert (missing.status_code, missing.json()["code"]) == (404, "CODE_NOT_FOUND")
    invalid = await env.get("/resolve", value="<script>")
    assert (invalid.status_code, invalid.json()["code"]) == (422, "INVALID_CODE")
    assert (await env.get("/resolve", {"Authorization": "Bearer x"}, value="L-1")).status_code == 401
