"""Receipts by tracking mode (ADR-012), idempotency, roles and the ledger."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from .helpers import ACME, ARCHIVE, BOLT, CABLE, FLOUR, MAIN, NUT, SENSOR, WH1, WH2, Env, key, sku

TODAY = datetime.now(UTC).date()


async def test_lot_receipt_waits_for_qc_with_a_generated_lot_and_default_expiry(env: Env) -> None:
    result = await env.receive(BOLT, "120")
    [item] = result["stock_items"]
    assert item["kind"] == "lot"
    assert item["code"] == f"LT-{TODAY:%Y%m%d}-001"
    assert item["expiry_date"] == (TODAY + timedelta(days=365)).isoformat()
    assert result["movements"] == [
        {
            "stock_item_id": item["id"],
            "code": item["code"],
            "item_kind": "lot",
            "sku_id": BOLT,
            "facility_id": WH1,
            "store_id": result["movements"][0]["store_id"],
            "from_status": None,
            "to_status": "pending",
            "quantity": "120.000000",
            "ledger_kind": "receipt",
        }
    ]
    balance = await env.balance(BOLT)
    assert balance is not None
    assert (balance["on_hand"], balance["pending_qc"], balance["available"]) == (
        "120.000000",
        "120.000000",
        "0.000000",
    )
    ledger = (await env.get("/ledger", sku_id=BOLT)).json()["items"]
    assert [(e["direction"], e["kind"], e["qc_status"], e["actor"]) for e in ledger] == [
        ("in", "receipt", "pending", "svc-workflow")
    ]


async def test_receiving_into_an_existing_lot_tops_it_up_but_not_with_another_expiry(env: Env) -> None:
    first = await env.receive(BOLT, "10", lot_code="sup-77", expiry_date="2027-01-31")
    assert first["stock_items"][0]["code"] == "SUP-77"
    again = await env.receive(BOLT, "5", lot_code="SUP-77")
    assert again["stock_items"] == []
    assert again["movements"][0]["stock_item_id"] == first["stock_items"][0]["id"]
    clash = await env.tx(
        "receipt",
        [
            {
                "sku_id": BOLT,
                "facility_id": WH1,
                "quantity": "1",
                "lot_code": "SUP-77",
                "expiry_date": "2027-02-01",
            }
        ],
    )
    assert clash.status_code == 409
    assert clash.json()["code"] == "LOT_EXPIRY_MISMATCH"
    balance = await env.balance(BOLT)
    assert balance is not None and balance["on_hand"] == "15.000000"


async def test_manufacture_date_is_kept_and_shelf_life_counts_from_it(env: Env) -> None:
    made = TODAY - timedelta(days=30)
    lot = await env.receive(
        BOLT, "10", lot_code="M-1", manufacture_date=made.isoformat(), supplier_code="BATCH-42"
    )
    [item] = lot["stock_items"]
    assert item["manufacture_date"] == made.isoformat()
    assert item["expiry_date"] == (made + timedelta(days=365)).isoformat()
    again = await env.tx(
        "receipt",
        [
            {
                "sku_id": BOLT,
                "facility_id": WH1,
                "quantity": "1",
                "lot_code": "M-1",
                "manufacture_date": TODAY.isoformat(),
            }
        ],
    )
    assert (again.status_code, again.json()["code"]) == (409, "LOT_MANUFACTURE_MISMATCH")

    future = await env.tx(
        "receipt",
        [
            {
                "sku_id": NUT,
                "facility_id": WH1,
                "quantity": "1",
                "manufacture_date": (TODAY + timedelta(days=2)).isoformat(),
            }
        ],
    )
    assert (future.status_code, future.json()["code"]) == (422, "MANUFACTURE_DATE_FUTURE")
    backwards = await env.tx(
        "receipt",
        [
            {
                "sku_id": NUT,
                "facility_id": WH1,
                "quantity": "1",
                "manufacture_date": made.isoformat(),
                "expiry_date": (made - timedelta(days=1)).isoformat(),
            }
        ],
    )
    assert (backwards.status_code, backwards.json()["code"]) == (422, "EXPIRY_BEFORE_MANUFACTURE")

    units = await env.receive(SENSOR, "2", block_size=2, manufacture_date=made.isoformat())
    assert {i["manufacture_date"] for i in units["stock_items"]} == {made.isoformat()}
    stock = {s["code"]: s for s in (await env.get("/stock", order="code")).json()["items"]}
    assert stock["M-1"]["manufacture_date"] == made.isoformat()
    assert stock["M-1"]["supplier_code"] == "BATCH-42"
    assert stock[f"{units['packs'][0]['code']}-U2"]["manufacture_date"] == made.isoformat()
    assert stock[f"{units['packs'][0]['code']}-U2"]["unit_index"] == 2


async def test_sku_without_qc_is_available_at_once(env: Env) -> None:
    await env.receive(NUT, "40")
    balance = await env.balance(NUT)
    assert balance is not None
    assert (balance["pending_qc"], balance["available"]) == ("0.000000", "40.000000")


async def test_serialized_receipt_mints_packs_and_unit_codes(env: Env) -> None:
    result = await env.receive(SENSOR, "7", unit_expiry=[None] * 6 + ["2027-05-01"])
    assert [p["code"] for p in result["packs"]] == ["PK-000001", "PK-000002", "PK-000003"]
    assert [p["received_quantity"] for p in result["packs"]] == ["3.000000", "3.000000", "1.000000"]
    codes = [i["code"] for i in result["stock_items"]]
    assert codes == [
        "PK-000001-U1",
        "PK-000001-U2",
        "PK-000001-U3",
        "PK-000002-U1",
        "PK-000002-U2",
        "PK-000002-U3",
        "PK-000003-U1",
    ]
    assert result["stock_items"][-1]["expiry_date"] == "2027-05-01"
    nxt = await env.receive(SENSOR, "2", block_size=2)
    assert [p["code"] for p in nxt["packs"]] == ["PK-000004"]

    wrong = await env.tx(
        "receipt", [{"sku_id": SENSOR, "facility_id": WH1, "quantity": "2", "unit_expiry": [None]}]
    )
    assert wrong.json()["code"] == "UNIT_EXPIRY_COUNT"
    fraction = await env.tx("receipt", [{"sku_id": SENSOR, "facility_id": WH1, "quantity": "1.5"}])
    assert fraction.json()["code"] == "QUANTITY_PRECISION"


async def test_mixed_expiry_pack_is_split_into_groups(env: Env) -> None:
    result = await env.receive(
        FLOUR,
        "50",
        groups=[
            {"quantity": "30", "expiry_date": "2027-03-01"},
            {"quantity": "15.5", "expiry_date": "2027-06-01"},
            {"quantity": "4.5", "expiry_date": "2027-09-01"},
        ],
    )
    [pack] = result["packs"]
    assert [i["code"] for i in result["stock_items"]] == [
        f"{pack['code']}-G1",
        f"{pack['code']}-G2",
        f"{pack['code']}-G3",
    ]
    detail = (await env.get(f"/packs/{pack['id']}")).json()
    assert detail["expiry_summary"] == "mixed"
    assert detail["earliest_expiry"] == "2027-03-01"
    assert detail["distinct_expiries"] == 3
    assert detail["quantity_remaining"] == "50.000000"
    assert [c["code"] for c in detail["contents"]] == [i["code"] for i in result["stock_items"]]

    uniform = await env.receive(FLOUR, "12.25", expiry_date="2027-01-01")
    listed = (await env.get("/packs", sku_id=FLOUR)).json()["items"]
    assert {p["code"]: p["expiry_summary"] for p in listed} == {
        pack["code"]: "mixed",
        uniform["packs"][0]["code"]: "uniform",
    }

    mismatch = await env.tx(
        "receipt", [{"sku_id": FLOUR, "facility_id": WH1, "quantity": "10", "groups": [{"quantity": "9"}]}]
    )
    assert mismatch.json()["code"] == "GROUPS_TOTAL_MISMATCH"
    precision = await env.tx("receipt", [{"sku_id": FLOUR, "facility_id": WH1, "quantity": "1.0005"}])
    assert precision.json()["code"] == "QUANTITY_PRECISION"
    lot = await env.tx("receipt", [{"sku_id": FLOUR, "facility_id": WH1, "quantity": "1", "lot_code": "X"}])
    assert lot.json()["code"] == "FIELD_NOT_APPLICABLE"


async def test_expiry_group_stock_is_split_into_packs_of_the_block_size(env: Env) -> None:
    drums = await env.receive(FLOUR, "450.5", block_size=200, expiry_date="2027-05-01")
    assert [p["received_quantity"] for p in drums["packs"]] == ["200.000000", "200.000000", "50.500000"]
    assert {i["expiry_date"] for i in drums["stock_items"]} == {"2027-05-01"}

    await env.event(
        "catalog.sku_updated", sku(FLOUR, "FLOUR", "expiry_group", uom="KG", default_block_size=25, version=2)
    )
    usual = await env.receive(FLOUR, "60")
    assert [p["received_quantity"] for p in usual["packs"]] == ["25.000000", "25.000000", "10.000000"]
    grouped = await env.receive(FLOUR, "60", groups=[{"quantity": "60", "expiry_date": "2027-01-01"}])
    assert len(grouped["packs"]) == 1


async def test_serialize_on_demand_receives_a_group_per_pack(env: Env) -> None:
    result = await env.receive(CABLE, "25", block_size=10)
    assert [p["received_quantity"] for p in result["packs"]] == ["10.000000", "10.000000", "5.000000"]
    assert {i["kind"] for i in result["stock_items"]} == {"expiry_group"}


async def test_a_retry_returns_the_first_result_and_a_reused_key_is_refused(env: Env) -> None:
    body = {
        "idempotency_key": key(),
        "kind": "receipt",
        "lines": [{"sku_id": NUT, "facility_id": WH1, "quantity": "3", "supplier_id": ACME}],
    }
    first = await env.post("/transactions", body)
    again = await env.post("/transactions", body)
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.headers["idempotent-replayed"] == "true"
    assert again.json() == first.json()
    balance = await env.balance(NUT)
    assert balance is not None and balance["on_hand"] == "3.000000"

    reused = await env.post(
        "/transactions",
        {**body, "lines": [{**body["lines"][0], "quantity": "4"}]},  # type: ignore[index]
    )
    assert reused.status_code == 409
    assert reused.json()["code"] == "IDEMPOTENCY_KEY_REUSED"


async def test_a_failed_request_leaves_nothing_and_can_be_retried_with_its_key(env: Env) -> None:
    await env.event(
        "catalog.sku_updated",
        sku(NUT, "NUT", "lot_quantity", requires_qc=False, status="inactive", version=2),
    )
    idem = key()
    refused = await env.tx(
        "receipt", [{"sku_id": NUT, "facility_id": WH1, "quantity": "1"}], idempotency_key=idem
    )
    assert refused.json()["code"] == "SKU_INACTIVE"
    assert await env.rows("SELECT id FROM inventory.transactions") == []
    await env.event("catalog.sku_updated", sku(NUT, "NUT", "lot_quantity", requires_qc=False, version=3))
    retried = await env.tx(
        "receipt", [{"sku_id": NUT, "facility_id": WH1, "quantity": "1"}], idempotency_key=idem
    )
    assert retried.status_code == 201


async def test_receipts_check_the_catalog_copy(env: Env) -> None:
    unknown = await env.tx(
        "receipt", [{"sku_id": "40000000-0000-4000-8000-0000000000ff", "facility_id": WH1, "quantity": "1"}]
    )
    assert (unknown.status_code, unknown.json()["code"]) == (422, "SKU_NOT_FOUND")
    archive = await env.ok(
        "receipt", [{"sku_id": NUT, "facility_id": WH2, "store_id": ARCHIVE, "quantity": "2"}]
    )
    assert archive["movements"][0]["store_id"] == ARCHIVE
    balance = await env.balance(NUT, WH2, ARCHIVE)
    assert balance is not None and balance["available"] == "0.000000"  # archive stock is not available


async def test_only_the_workflow_service_posts_documents(env: Env) -> None:
    line = [{"sku_id": NUT, "facility_id": WH1, "quantity": "1"}]
    for headers in (env.supervisor, env.auth(["tenant_admin"])):
        denied = await env.tx("receipt", line, headers)
        assert (denied.status_code, denied.json()["code"]) == (403, "ROLE_NOT_ALLOWED")
    assert (await env.tx("receipt", line, env.auth(["operator"]))).status_code == 403
    scoped = await env.tx("receipt", line, env.auth(["service_worker"], scopes=["WH-02.*"]))
    assert (scoped.status_code, scoped.json()["code"]) == (403, "FACILITY_OUT_OF_SCOPE")


async def test_ledger_is_append_only_and_events_go_to_the_outbox(env: Env) -> None:
    result = await env.receive(NUT, "2")
    try:
        await env.rows("UPDATE inventory.ledger_entries SET quantity = 1 RETURNING id")
    except Exception as exc:  # noqa: BLE001
        assert "append-only" in str(exc)
    else:
        raise AssertionError("ledger update was allowed")
    events = await env.rows("SELECT event_type, key, payload FROM inventory.outbox ORDER BY occurred_at")
    assert [(e["event_type"], e["key"]) for e in events] == [
        ("inventory.stock_received", result["id"]),
        ("inventory.position_changed", f"{WH1}:{MAIN}"),
    ]
    assert events[1]["payload"]["payload"]["stock_items"] == 1
    assert events[0]["payload"]["payload"]["movements"][0]["quantity"] == "2.000000"
