"""QC gate, FEFO/FIFO allocation, reservations, consumption, serialize on demand, adjustments, scopes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from .helpers import ARCHIVE, BOLT, CABLE, FLOUR, MAIN, NUT, PROD, SENSOR, WH1, WH1_A, WH2, Env

TODAY = datetime.now(UTC).date()
DOC = {"document_type": "stock_issue", "document_id": str(uuid.uuid4())}


def at(
    item: dict[str, Any], quantity: str | None = None, store: str = MAIN, facility: str = WH1
) -> dict[str, Any]:
    line: dict[str, Any] = {"stock_item_id": item["id"], "facility_id": facility, "store_id": store}
    if quantity is not None:
        line["quantity"] = quantity
    return line


async def test_partial_qc_splits_a_lot_into_passed_and_failed(env: Env) -> None:
    [lot] = (await env.receive(BOLT, "100"))["stock_items"]
    await env.ok("qc", [{**at(lot, "90"), "decision": "pass"}])
    result = await env.ok("qc", [{**at(lot), "decision": "fail", "reason_code": "damaged"}])
    assert result["movements"][0]["quantity"] == "10.000000"  # everything still pending
    balance = await env.balance(BOLT)
    assert balance is not None
    assert (balance["pending_qc"], balance["qc_failed"], balance["available"]) == (
        "0.000000",
        "10.000000",
        "90.000000",
    )
    again = await env.tx("qc", [{**at(lot), "decision": "pass"}])
    assert again.json()["code"] == "NOTHING_PENDING_QC"
    events = [
        r["event_type"]
        for r in await env.rows(
            "SELECT event_type FROM inventory.outbox "
            "WHERE event_type <> 'inventory.position_changed' ORDER BY occurred_at"
        )
    ]
    assert events == ["inventory.stock_received", "inventory.qc_passed", "inventory.qc_failed"]


async def test_a_pack_decision_covers_all_its_pending_units(env: Env) -> None:
    received = await env.receive(SENSOR, "3")
    [pack] = received["packs"]
    unit = received["stock_items"][0]
    await env.ok("qc", [{**at(unit), "decision": "fail"}])
    result = await env.ok(
        "qc", [{"pack_id": pack["id"], "facility_id": WH1, "store_id": MAIN, "decision": "pass"}]
    )
    assert [m["code"] for m in result["movements"]] == ["PK-000001-U2", "PK-000001-U3"]
    with_quantity = await env.tx(
        "qc",
        [{"pack_id": pack["id"], "facility_id": WH1, "store_id": MAIN, "decision": "pass", "quantity": "1"}],
    )
    assert with_quantity.status_code == 422


async def test_stock_cannot_be_consumed_before_or_after_failing_qc(env: Env) -> None:
    [lot] = (await env.receive(BOLT, "5"))["stock_items"]
    pending = await env.tx("consumption", [at(lot, "1")])
    assert (pending.status_code, pending.json()["code"]) == (409, "QC_PENDING")
    await env.ok("qc", [{**at(lot), "decision": "fail"}])
    failed = await env.tx("consumption", [at(lot, "1")])
    assert failed.json()["code"] == "QC_FAILED"


async def released(env: Env, sku_id: str, quantity: str, **line: Any) -> list[dict[str, Any]]:
    """Receive and pass QC (when the SKU needs it). Returns the stock items received."""
    result = await env.receive(sku_id, quantity, **line)
    pending = {m["stock_item_id"] for m in result["movements"] if m["to_status"] == "pending"}
    received = [{"id": m["stock_item_id"]} for m in result["movements"]]
    for item in received:
        if item["id"] in pending:
            where = at(item, facility=line.get("facility", WH1), store=line.get("store_id", MAIN))
            await env.ok("qc", [{**where, "decision": "pass"}])
    return received


async def test_fefo_picks_earliest_expiry_across_lots_and_groups_and_skips_unusable_stock(env: Env) -> None:
    soon = (TODAY + timedelta(days=30)).isoformat()
    later = (TODAY + timedelta(days=90)).isoformat()
    expired = (TODAY - timedelta(days=1)).isoformat()
    await released(
        env,
        FLOUR,
        "10",
        groups=[{"quantity": "6", "expiry_date": later}, {"quantity": "4", "expiry_date": soon}],
    )
    await released(env, FLOUR, "5", expiry_date=expired)
    await released(env, FLOUR, "50", store_id=ARCHIVE, expiry_date=soon)
    await env.receive(FLOUR, "50", expiry_date=soon)  # still pending QC

    preview = (await env.post("/allocations/preview", {"sku_id": FLOUR, "quantity": "7"}, env.viewer)).json()
    assert [(p["code"], p["quantity"], p["expiry_date"]) for p in preview["picks"]] == [
        ("PK-000001-G2", "4.000000", soon),
        ("PK-000001-G1", "3.000000", later),
    ]
    assert (preview["allocatable"], preview["shortage"]) == ("7.000000", "0.000000")
    assert preview["picks"][0]["pack_code"] == "PK-000001"

    short = (await env.post("/allocations/preview", {"sku_id": FLOUR, "quantity": "12"}, env.viewer)).json()
    assert (short["allocatable"], short["shortage"]) == ("10.000000", "2.000000")
    balance = await env.balance(FLOUR)
    assert balance is not None and (balance["expired"], balance["available"]) == ("5.000000", "10.000000")


async def test_fifo_follows_receipt_order(env: Env) -> None:
    first = await released(env, NUT, "2", expiry_date=(TODAY + timedelta(days=200)).isoformat())
    await released(env, NUT, "2", expiry_date=(TODAY + timedelta(days=20)).isoformat())
    fifo = (
        await env.post(
            "/allocations/preview", {"sku_id": NUT, "quantity": "1", "strategy": "fifo"}, env.viewer
        )
    ).json()
    fefo = (await env.post("/allocations/preview", {"sku_id": NUT, "quantity": "1"}, env.viewer)).json()
    assert fifo["picks"][0]["stock_item_id"] == first[0]["id"]
    assert fefo["picks"][0]["stock_item_id"] != first[0]["id"]


async def test_units_of_a_pack_are_picked_in_unit_order(env: Env) -> None:
    await released(env, SENSOR, "22", block_size=11)
    preview = (
        await env.post("/allocations/preview", {"sku_id": SENSOR, "quantity": "12"}, env.viewer)
    ).json()
    codes = [p["code"] for p in preview["picks"]]
    assert codes == [f"PK-000001-U{n}" for n in range(1, 12)] + ["PK-000002-U1"]


async def test_preview_can_be_limited_to_a_facility_subtree_and_store(env: Env) -> None:
    await released(env, NUT, "3", facility=WH1_A)
    await released(env, NUT, "4", facility=WH2)
    await released(env, NUT, "5", facility=WH1, store_id=PROD)
    preview = (
        await env.post(
            "/allocations/preview", {"sku_id": NUT, "quantity": "20", "facility_id": WH1}, env.viewer
        )
    ).json()
    assert preview["allocatable"] == "8.000000"
    in_prod = (
        await env.post(
            "/allocations/preview", {"sku_id": NUT, "quantity": "20", "store_id": PROD}, env.viewer
        )
    ).json()
    assert in_prod["allocatable"] == "5.000000"
    scoped = await env.post(
        "/allocations/preview", {"sku_id": NUT, "quantity": "20"}, env.auth(["operator"], scopes=["WH-02"])
    )
    assert scoped.json()["allocatable"] == "4.000000"


async def test_reserve_consume_and_release(env: Env) -> None:
    await released(env, NUT, "10")
    reserved = await env.ok("reserve", [{"sku_id": NUT, "quantity": "6"}], **DOC)
    [reservation] = reserved["reservations"]
    assert (reservation["status"], reservation["open_quantity"]) == ("active", "6.000000")
    balance = await env.balance(NUT)
    assert balance is not None and (balance["reserved"], balance["available"]) == ("6.000000", "4.000000")

    too_much = await env.tx("reserve", [{"sku_id": NUT, "quantity": "5"}], **DOC)
    assert (too_much.status_code, too_much.json()["code"]) == (409, "INSUFFICIENT_STOCK")
    assert too_much.json()["extras"]["available"] == "4.000000"

    item = {"id": reservation["stock_item_id"]}
    free_only = await env.tx("consumption", [at(item, "5")])
    assert free_only.json()["code"] == "INSUFFICIENT_STOCK"  # 4 free, the rest is reserved for the issue
    consumed = await env.ok("consumption", [{**at(item, "4"), "reservation_id": reservation["id"]}])
    assert consumed["reservations"][0]["open_quantity"] == "2.000000"

    released_ = await env.ok("release", [{"reservation_id": reservation["id"]}])
    assert released_["reservations"][0]["status"] == "released"
    balance = await env.balance(NUT)
    assert balance is not None and (balance["on_hand"], balance["reserved"], balance["available"]) == (
        "6.000000",
        "0.000000",
        "6.000000",
    )
    closed = await env.tx("release", [{"reservation_id": reservation["id"]}])
    assert closed.json()["code"] == "RESERVATION_CLOSED"
    listed = (await env.get("/reservations", document_id=DOC["document_id"])).json()["items"]
    assert [r["status"] for r in listed] == ["released"]


async def test_reservation_needs_a_document_and_expired_stock_cannot_be_used(env: Env) -> None:
    [lot] = await released(env, NUT, "3", expiry_date=(TODAY - timedelta(days=2)).isoformat())
    assert (await env.tx("reserve", [{"sku_id": NUT, "quantity": "1"}])).status_code == 422
    explicit = await env.tx("reserve", [at(lot, "1")], **DOC)
    assert explicit.json()["code"] == "STOCK_EXPIRED"
    consume = await env.tx("consumption", [at(lot, "1")])
    assert consume.json()["code"] == "STOCK_EXPIRED"
    archived = await released(env, NUT, "2", store_id=ARCHIVE)
    assert (await env.tx("consumption", [at(archived[0], "1", store=ARCHIVE)])).json()[
        "code"
    ] == "STORE_NOT_ALLOCATABLE"


async def test_serialize_on_demand_gives_units_codes_that_continue_per_pack(env: Env) -> None:
    [group] = await released(env, CABLE, "5", manufacture_date="2026-01-15")
    first = await env.ok("serialize", [at(group, None) | {"quantity": 2}])
    assert [i["code"] for i in first["stock_items"]] == ["PK-000001-U1", "PK-000001-U2"]
    assert {i["manufacture_date"] for i in first["stock_items"]} == {"2026-01-15"}
    second = await env.ok("serialize", [at(group, None) | {"quantity": 1}])
    assert [i["code"] for i in second["stock_items"]] == ["PK-000001-U3"]
    stock = (await env.get("/stock", sku_id=CABLE, order="code")).json()["items"]
    assert [(s["code"], s["quantity"]) for s in stock] == [
        ("PK-000001-G1", "2.000000"),
        ("PK-000001-U1", "1.000000"),
        ("PK-000001-U2", "1.000000"),
        ("PK-000001-U3", "1.000000"),
    ]
    sensors = await released(env, SENSOR, "1")
    refused = await env.tx("serialize", [at(sensors[0], None) | {"quantity": 1}])
    assert refused.json()["code"] == "NOT_SERIALIZABLE"


async def test_adjustments_need_a_reason_and_cannot_dip_into_reserved_stock(env: Env) -> None:
    [lot] = await released(env, NUT, "5")
    line = {**at(lot), "qc_status": "passed", "delta": "-2"}
    assert (await env.tx("adjustment", [line], env.supervisor)).status_code == 422
    ok = await env.tx("adjustment", [line], env.supervisor, reason="Cycle count")
    assert ok.status_code == 201, ok.text
    await env.ok("reserve", [at(lot, "3")], **DOC)
    blocked = await env.tx("adjustment", [line], env.supervisor, reason="Damaged")
    assert blocked.json()["code"] == "INSUFFICIENT_STOCK"
    up = await env.tx("adjustment", [{**line, "delta": "1.5"}], env.supervisor, reason="Found")
    assert up.json()["code"] == "QUANTITY_PRECISION"
    assert (await env.tx("adjustment", [line], env.auth(["operator"]), reason="x")).status_code == 403

    [unit] = await released(env, SENSOR, "1")
    twice = await env.tx(
        "adjustment", [{**at(unit), "qc_status": "passed", "delta": "1"}], env.supervisor, reason="Found"
    )
    assert twice.json()["code"] == "SERIAL_QUANTITY"


async def test_an_adjustment_with_the_counted_quantity_is_refused_when_stock_changed(env: Env) -> None:
    [lot] = await released(env, NUT, "5")
    line = {**at(lot), "qc_status": "passed", "delta": "-1", "expected": "4"}
    stale = await env.tx("adjustment", [line], env.supervisor, reason="Cycle count")
    assert stale.status_code == 409 and stale.json()["code"] == "STOCK_CHANGED"
    assert stale.json()["extras"]["current"] == "5.000000"
    fresh = await env.tx("adjustment", [{**line, "expected": "5"}], env.supervisor, reason="Cycle count")
    assert fresh.status_code == 201, fresh.text
    stock = (await env.get("/stock", sku_id=NUT)).json()["items"]
    assert [s["quantity"] for s in stock] == ["4.000000"]


async def test_balances_and_stock_sort_and_filter_by_column(env: Env) -> None:
    await env.receive(NUT, "1", facility=WH1)
    await env.receive(NUT, "2", facility=WH2)
    rows = (await env.get("/balances", sort="-on_hand")).json()["items"]
    assert [r["facility_code"] for r in rows] == ["WH-02", "WH-01"]
    rows = (await env.get("/balances", filter=["on_hand:<2", "place:wh-01"])).json()["items"]
    assert [r["facility_code"] for r in rows] == ["WH-01"]
    stock = (await env.get("/stock", sort="-quantity")).json()["items"]
    assert [s["quantity"] for s in stock] == ["2.000000", "1.000000"]
    qc = stock[0]["qc_status"]
    assert (await env.get("/stock", filter=[f"qc:{qc}"])).json()["total"] == 2
    today = TODAY.isoformat()
    received = await env.get("/stock", filter=[f"received:{today}..{today}", "place:WH-02"])
    assert received.json()["total"] == 1
    assert (await env.get("/stock", filter=["quantity:lots"])).json()["code"] == "FILTER_INVALID"


async def test_reads_respect_facility_scope_and_tenant(env: Env) -> None:
    await env.receive(NUT, "1", facility=WH1)
    await env.receive(NUT, "2", facility=WH2)
    scoped = env.auth(["viewer"], scopes=["WH-02"])
    rows = (await env.get("/balances", scoped)).json()["items"]
    assert [r["facility_code"] for r in rows] == ["WH-02"]
    ledger = (await env.get("/ledger", scoped)).json()
    assert ledger["total"] == 1
    out_of_scope = await env.get("/balances", scoped, facility_id=WH1)
    assert out_of_scope.json()["code"] == "FACILITY_OUT_OF_SCOPE"
    other = env.auth(["viewer"], tenant_id="00000000-0000-4000-8000-000000000002")
    assert (await env.get("/balances", other)).json()["total"] == 0
    subtree = (await env.get("/balances", facility_id=WH1)).json()["items"]
    assert [r["facility_code"] for r in subtree] == ["WH-01"]
