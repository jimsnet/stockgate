"""Supplier codes on receipt: one code names one pack or lot delivery; repeats need an override."""

from __future__ import annotations

from .helpers import ACME, BOLT, BOLTCO, CABLE, FLOUR, NUT, SENSOR, WH1, WH2, Env, key


async def test_every_receipt_line_names_its_supplier(env: Env) -> None:
    body = {
        "idempotency_key": key(),
        "kind": "receipt",
        "lines": [{"sku_id": NUT, "facility_id": WH1, "quantity": "1"}],
    }
    response = await env.post("/transactions", body)
    assert response.status_code == 422
    assert response.json()["extras"]["errors"][0]["loc"][-1] == "supplier_id"


async def test_supplier_is_recorded_on_packs_and_items(env: Env) -> None:
    drums = await env.receive(FLOUR, "200.5", supplier_id=BOLTCO)
    assert drums["packs"][0]["supplier_id"] == BOLTCO
    lot = await env.receive(NUT, "5")
    rows = await env.rows("SELECT code, supplier_id::text AS s FROM inventory.stock_items ORDER BY code")
    assert {r["s"] for r in rows} == {ACME, BOLTCO}
    assert drums["supplier_codes"] == [] and lot["supplier_codes"] == []


async def test_a_supplier_code_names_one_pack(env: Env) -> None:
    result = await env.receive(
        SENSOR, "3", supplier_code="(01)09506000134352(21)S1", supplier_raw="]d2019506..."
    )
    [entry] = result["supplier_codes"]
    [pack] = result["packs"]
    assert (entry["pack_id"], entry["pack_code"], entry["supplier_id"]) == (pack["id"], pack["code"], ACME)
    assert entry["stock_item_code"] == f"{pack['code']}-1"
    assert entry["override_reason"] is None

    split = await env.tx(
        "receipt",
        [{"sku_id": CABLE, "facility_id": WH1, "quantity": "4", "block_size": 2, "supplier_code": "C1"}],
    )
    assert (split.status_code, split.json()["code"]) == (422, "SUPPLIER_CODE_ONE_PACK")
    assert await env.rows("SELECT 1 FROM inventory.packs WHERE sku_id = :s", s=CABLE) == []

    lot = await env.receive(BOLT, "50", lot_code="B-7", supplier_code="DRUM-9")
    assert lot["supplier_codes"][0]["stock_item_code"] == "B-7"
    assert lot["supplier_codes"][0]["pack_id"] is None


async def test_a_repeat_is_refused_unless_someone_overrides_it(env: Env) -> None:
    first = await env.receive(FLOUR, "10", supplier_code="X-1", supplier_raw="raw X-1")
    again = await env.tx(
        "receipt", [{"sku_id": FLOUR, "facility_id": WH2, "quantity": "10", "supplier_code": "X-1"}]
    )
    assert (again.status_code, again.json()["code"]) == (409, "DUPLICATE_SUPPLIER_CODE")
    extras = again.json()["extras"]
    assert extras["pack_code"] == first["packs"][0]["code"] and extras["supplier_code"] == "X-1"

    other_supplier = await env.receive(FLOUR, "10", supplier_code="X-1", supplier_id=BOLTCO)
    assert other_supplier["supplier_codes"][0]["override_reason"] is None

    allowed = await env.receive(
        FLOUR,
        "10",
        facility=WH2,
        supplier_code="X-1",
        override_reason="Supplier reprinted labels",
        override_by="sup-1",
    )
    assert allowed["supplier_codes"][0]["override_by"] == "sup-1"
    fresh = await env.receive(
        FLOUR, "1", supplier_code="NEW-1", override_reason="not needed", override_by="sup-1"
    )
    assert fresh["supplier_codes"][0]["override_reason"] is None, "a first receipt needs no override"

    same_tx = await env.tx(
        "receipt",
        [
            {"sku_id": FLOUR, "facility_id": WH1, "quantity": "1", "supplier_code": "TWIN"},
            {"sku_id": FLOUR, "facility_id": WH1, "quantity": "1", "supplier_code": "TWIN"},
        ],
    )
    assert same_tx.json()["code"] == "DUPLICATE_SUPPLIER_CODE"


async def test_look_up_earlier_receipts_of_a_code(env: Env) -> None:
    await env.receive(FLOUR, "10", supplier_code="X-1", supplier_raw="https://acme.example/p/X-1")
    await env.receive(FLOUR, "10", supplier_code="X-1", override_reason="relabelled", override_by="sup-1")
    found = (await env.get("/supplier-codes", supplier_id=ACME, code="X-1")).json()
    assert found["total"] == 2
    assert [e["override_by"] for e in found["items"]] == ["sup-1", None]
    by_raw = (await env.get("/supplier-codes", raw="https://acme.example/p/X-1")).json()
    assert [e["code"] for e in by_raw["items"]] == ["X-1"]
    assert (await env.get("/supplier-codes", supplier_id=BOLTCO)).json()["total"] == 0


async def test_override_needs_a_code_and_a_name(env: Env) -> None:
    lines = [
        {"sku_id": NUT, "facility_id": WH1, "quantity": "1", "override_reason": "x", "override_by": "s"},
        {"sku_id": NUT, "facility_id": WH1, "quantity": "1", "supplier_code": "A", "override_reason": "x"},
    ]
    for line in lines:
        assert (await env.tx("receipt", [line])).status_code == 422
