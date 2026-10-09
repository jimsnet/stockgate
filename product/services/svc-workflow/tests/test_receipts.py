"""Receipts and the QC inspections they open, with inventory's answers delivered through the real handlers."""

from __future__ import annotations

import uuid

from .helpers import ACME, BOLT, FLOUR, MAIN, NUT, OLDCO, WH1, WH2, Env, movement, ok

ITEM_A = str(uuid.uuid4())
ITEM_B = str(uuid.uuid4())


async def draft(env: Env, **extra: object) -> dict[str, object]:
    body = {
        "facility_id": WH1,
        "supplier_id": ACME,
        "source_ref": "PO-1",
        "lines": [{"sku_id": BOLT, "quantity": "10"}],
        **extra,
    }
    return ok(await env.post("/receipts", body), 201)


def header(**extra: object) -> dict[str, object]:
    return {"facility_id": WH1, "supplier_id": ACME, **extra}


async def test_posting_a_receipt_asks_inventory_and_opens_an_inspection_for_pending_stock(env: Env) -> None:
    receipt = await draft(
        env,
        lines=[
            {"sku_id": BOLT, "quantity": "10", "lot_code": "l-1", "manufacture_date": "2026-01-15"},
            {"sku_id": NUT, "quantity": "4"},
        ],
    )
    assert (receipt["number"], receipt["status"]) == ("RC-000001", "draft")
    assert [line["manufacture_date"] for line in receipt["lines"]] == ["2026-01-15", None]
    assert (receipt["supplier_code"], receipt["supplier_name"]) == ("ACME", "Acme Ltd")
    posted = ok(await env.post(f"/receipts/{receipt['id']}/post"), 202)
    assert posted["status"] == "posting"
    tx = await env.last_request()
    assert tx["kind"] == "receipt" and tx["document_type"] == "inbound_receipt"
    assert tx["idempotency_key"] == f"wf:{receipt['id']}:post:1"
    assert tx["lines"][0] == {
        "sku_id": BOLT,
        "facility_id": WH1,
        "quantity": "10.000000",
        "lot_code": "L-1",
        "manufacture_date": "2026-01-15",
        "supplier_id": ACME,
    }

    movements = [movement(ITEM_A, BOLT, "10", "pending"), movement(ITEM_B, NUT, "4", "passed")]
    await env.answer("inventory.stock_received", tx, movements=movements)
    await env.answer("inventory.stock_received", tx, movements=movements)  # a redelivery changes nothing
    receipt = ok(await env.get(f"/receipts/{receipt['id']}"))
    assert receipt["status"] == "posted" and receipt["posted_at"]
    inspections = ok(await env.get("/inspections", status="open"))
    assert inspections["total"] == 1
    by_code = ok(await env.get("/inspections", code="l-20261006-001"))
    assert [i["id"] for i in by_code["items"]] == [receipt["inspection_id"]]
    assert ok(await env.get("/inspections", code="P-404"))["total"] == 0
    inspection = ok(await env.get(f"/inspections/{receipt['inspection_id']}"))
    assert (inspection["number"], inspection["source_number"]) == ("QC-000001", "RC-000001")
    assert [(line["stock_item_id"], line["quantity"]) for line in inspection["lines"]] == [
        (ITEM_A, "10.000000")
    ]
    lines = f"/inspections/{receipt['inspection_id']}/lines"
    assert ok(await env.get(lines, filter=["result:pending", "quantity:>=10"], sort="-sku"))["total"] == 1
    assert ok(await env.get(lines, filter=["result:passed"]))["total"] == 0
    statuses = [e["payload"]["status"] for e in await env.outbox("workflow.document_status_changed")]
    assert statuses == ["draft", "posting", "posted", "open"]


async def test_a_rejected_posting_returns_the_receipt_to_draft_and_a_retry_uses_a_new_key(env: Env) -> None:
    receipt = await draft(env)
    ok(await env.post(f"/receipts/{receipt['id']}/post"), 202)
    first = await env.last_request()
    await env.reject(first, "SKU_INACTIVE")
    receipt = ok(await env.get(f"/receipts/{receipt['id']}"))
    assert receipt["status"] == "draft"
    assert receipt["last_error"]["code"] == "SKU_INACTIVE"
    ok(await env.post(f"/receipts/{receipt['id']}/post"), 202)
    second = await env.last_request()
    assert second["idempotency_key"].endswith(":post:2")
    await env.answer("inventory.stock_received", first)  # a late answer to the first attempt is ignored
    assert ok(await env.get(f"/receipts/{receipt['id']}"))["status"] == "posting"


async def test_receipt_validation(env: Env) -> None:
    response = await env.post("/receipts", header(lines=[{"sku_id": FLOUR, "quantity": "1.0001"}]))
    assert response.json()["code"] == "QUANTITY_PRECISION"
    response = await env.post(
        "/receipts", header(lines=[{"sku_id": NUT, "quantity": "1", "groups": [{"quantity": "1"}]}])
    )
    assert response.json()["code"] == "FIELD_NOT_APPLICABLE"
    future = {"sku_id": NUT, "quantity": "1", "manufacture_date": "2999-01-01"}
    response = await env.post("/receipts", header(lines=[future]))
    assert response.json()["code"] == "MANUFACTURE_DATE_FUTURE"
    backwards = {
        "sku_id": FLOUR,
        "quantity": "2",
        "manufacture_date": "2026-01-15",
        "groups": [
            {"quantity": "1", "expiry_date": "2027-01-01"},
            {"quantity": "1", "expiry_date": "2026-01-14"},
        ],
    }
    response = await env.post("/receipts", header(lines=[backwards]))
    assert response.json()["code"] == "EXPIRY_BEFORE_MANUFACTURE"
    response = await env.post("/receipts", header(lines=[{"sku_id": str(uuid.uuid4()), "quantity": "1"}]))
    assert (response.status_code, response.json()["code"]) == (422, "SKU_NOT_FOUND")
    empty = ok(await env.post("/receipts", header()), 201)
    assert (await env.post(f"/receipts/{empty['id']}/post")).json()["code"] == "NO_LINES"
    outside = env.auth(["operator"], scopes=["WH-02"])
    assert (await env.post("/receipts", header(), outside)).status_code == 403
    assert ok(await env.get("/receipts", outside))["total"] == 0
    viewer = env.auth(["viewer"])
    assert (await env.post("/receipts", header(facility_id=WH2), viewer)).status_code == 403


async def test_lists_sort_and_filter_by_column(env: Env) -> None:
    first = await draft(env, source_ref="PO-7")
    second = await draft(env, source_ref="PO-8", lines=[{"sku_id": BOLT, "quantity": "1"}] * 2)

    def numbers(page: dict[str, object]) -> list[object]:
        return [r["number"] for r in page["items"]]  # type: ignore[attr-defined]

    assert numbers(ok(await env.get("/receipts", sort="number"))) == [first["number"], second["number"]]
    assert numbers(ok(await env.get("/receipts", sort="-lines"))) == [second["number"], first["number"]]
    assert numbers(ok(await env.get("/receipts", filter=["ref:po-8"]))) == [second["number"]]
    both = ["lines:>=2", "status:draft", "created:2000-01-01..2999-12-31"]
    assert numbers(ok(await env.get("/receipts", filter=both))) == [second["number"]]
    assert ok(await env.get("/receipts", filter=["status:dra"]))["total"] == 0
    bad = await env.get("/receipts", filter=["lines:many"])
    assert (bad.status_code, bad.json()["code"]) == (422, "FILTER_INVALID")
    assert (await env.get("/receipts", sort="secret")).json()["code"] == "SORT_INVALID"
    assert ok(await env.get("/inspections", sort="-progress", filter=["source:rc"]))["total"] == 0
    assert ok(await env.get("/issues", sort="makes", filter=["needed:2026-01-01"]))["total"] == 0
    assert ok(await env.get("/transfers", sort="from", filter=["to:wh"]))["total"] == 0
    assert ok(await env.get("/recipes", sort="-updated", filter=["makes:x"]))["total"] == 0


async def test_every_receipt_has_an_active_supplier(env: Env) -> None:
    missing = await env.post("/receipts", {"facility_id": WH1})
    assert missing.status_code == 422
    unknown = await env.post("/receipts", header(supplier_id=str(uuid.uuid4())))
    assert unknown.json()["code"] == "SUPPLIER_NOT_FOUND"
    inactive = await env.post("/receipts", header(supplier_id=OLDCO))
    assert inactive.json()["code"] == "SUPPLIER_INACTIVE"

    receipt = await draft(env)
    await env.event(
        "catalog.supplier_updated",
        {"id": ACME, "code": "ACME", "name": "Acme Ltd", "status": "inactive", "version": 2},
    )
    refused = await env.post(f"/receipts/{receipt['id']}/post")
    assert refused.json()["code"] == "SUPPLIER_INACTIVE"
    listed = ok(await env.get("/receipts", q="acme"))
    assert [r["number"] for r in listed["items"]] == [receipt["number"]]
    assert ok(await env.get("/receipts", supplier_id=OLDCO))["total"] == 0


async def test_supplier_codes_travel_to_inventory_and_repeats_need_a_supervisor(env: Env) -> None:
    line = {
        "sku_id": FLOUR,
        "quantity": "5",
        "supplier_code": "(01)09506000134352(21)S1",
        "supplier_raw": "]d2…",
    }
    twice = await env.post("/receipts", header(lines=[line, line]))
    assert (twice.status_code, twice.json()["code"]) == (422, "DUPLICATE_SUPPLIER_CODE")
    no_code = await env.post(
        "/receipts", header(lines=[{"sku_id": FLOUR, "quantity": "5", "override_reason": "x"}])
    )
    assert no_code.status_code == 422

    repeat = {**line, "override_reason": "Supplier reprinted the label"}
    denied = await env.post("/receipts", header(lines=[repeat]))
    assert (denied.status_code, denied.json()["code"]) == (403, "OVERRIDE_NOT_ALLOWED")
    receipt = ok(await env.post("/receipts", header(lines=[repeat]), env.supervisor), 201)
    assert receipt["lines"][0]["override_by"] == "supervisor-1"

    path = f"/receipts/{receipt['id']}"
    resaved = ok(await env.put(path, header(source_ref="DN-7", lines=[repeat])))
    assert resaved["lines"][0]["override_by"] == "supervisor-1", (
        "an operator may keep a supervisor's override"
    )
    changed = await env.put(path, header(lines=[{**repeat, "override_reason": "another reason"}]))
    assert changed.json()["code"] == "OVERRIDE_NOT_ALLOWED"

    ok(await env.post(f"{path}/post"), 202)
    tx = await env.last_request()
    sent = tx["lines"][0]
    assert (sent["supplier_id"], sent["supplier_code"], sent["supplier_raw"]) == (
        ACME,
        line["supplier_code"],
        "]d2…",
    )
    assert (sent["override_reason"], sent["override_by"]) == ("Supplier reprinted the label", "supervisor-1")
    codes = [
        {
            "code": line["supplier_code"],
            "pack_code": "P-000001",
            "stock_item_code": "P-000001-G1",
            "override_by": "supervisor-1",
        }
    ]
    await env.answer("inventory.stock_received", tx, supplier_codes=codes)
    assert ok(await env.get(path))["result"]["supplier_codes"] == codes


async def test_edit_and_cancel_only_while_draft_with_optional_if_match(env: Env) -> None:
    receipt = await draft(env)
    path = f"/receipts/{receipt['id']}"
    stale = await env.client.put(
        "/api/workflow/v1" + path,
        json=header(lines=[]),
        headers={**env.operator, "If-Match": '"99"'},
    )
    assert stale.status_code == 412
    edited = ok(await env.put(path, header(store_id=MAIN, lines=[{"sku_id": NUT, "quantity": "2"}])))
    assert edited["version"] == 2 and edited["lines"][0]["sku_code"] == "NUT"
    assert ok(await env.post(f"{path}/cancel"))["status"] == "cancelled"
    assert (await env.post(f"{path}/post")).json()["code"] == "INVALID_STATUS"


async def test_inspection_decisions_and_completion_post_one_qc_transaction(env: Env) -> None:
    receipt = await draft(env)
    ok(await env.post(f"/receipts/{receipt['id']}/post"), 202)
    await env.answer(
        "inventory.stock_received",
        await env.last_request(),
        movements=[
            movement(ITEM_A, BOLT, "6", "pending"),
            movement(ITEM_B, BOLT, "4", "pending", code="L-2"),
        ],
    )
    inspection_id = ok(await env.get(f"/receipts/{receipt['id']}"))["inspection_id"]
    path = f"/inspections/{inspection_id}"
    assert (await env.post(f"{path}/complete", headers=env.inspector)).json()["code"] == "UNDECIDED_LINES"
    wrong = await env.put(
        f"{path}/decisions",
        {"lines": [{"line_no": 1, "passed_quantity": "5", "failed_quantity": "0"}]},
        env.inspector,
    )
    assert wrong.json()["code"] == "DECISION_TOTAL_MISMATCH"
    no_reason = await env.put(
        f"{path}/decisions",
        {"lines": [{"line_no": 1, "passed_quantity": "5", "failed_quantity": "1"}]},
        env.inspector,
    )
    assert no_reason.status_code == 422
    assert (
        await env.put(
            f"{path}/decisions", {"lines": [{"line_no": 1, "passed_quantity": "6", "failed_quantity": "0"}]}
        )
    ).status_code == 403
    decided = ok(
        await env.put(
            f"{path}/decisions",
            {
                "lines": [
                    {"line_no": 1, "passed_quantity": "5", "failed_quantity": "1", "reason_code": "damaged"},
                    {"line_no": 2, "passed_quantity": "4", "failed_quantity": "0"},
                ]
            },
            env.inspector,
        )
    )
    assert decided["decided_count"] == 2
    assert ok(await env.post(f"{path}/complete", headers=env.inspector), 202)["status"] == "posting"
    tx = await env.last_request()
    assert tx["kind"] == "qc"
    assert [(line["stock_item_id"], line["decision"], line["quantity"]) for line in tx["lines"]] == [
        (ITEM_A, "pass", "5.000000"),
        (ITEM_A, "fail", "1.000000"),
        (ITEM_B, "pass", "4.000000"),
    ]
    assert tx["lines"][1]["reason_code"] == "damaged"
    await env.answer("inventory.qc_passed", tx)
    await env.answer("inventory.qc_failed", tx)
    done = ok(await env.get(path))
    assert done["status"] == "completed" and done["completed_by"] == "user-from-request"
    assert ok(await env.get("/inspections", status="open"))["total"] == 0


async def test_whoever_writes_a_document_has_their_name_kept(env: Env) -> None:
    token = env.keys.token(roles=["operator"], facility_scopes=["*"], sub="operator-1", name="Ravi Kumar")
    ok(
        await env.post(
            "/receipts",
            {"facility_id": WH1, "supplier_id": ACME, "lines": []},
            {"Authorization": f"Bearer {token}"},
        ),
        201,
    )
    viewer = env.auth(["viewer"], sub="viewer-1")
    assert ok(await env.get("/people", viewer, id=["operator-1", "nobody"])) == {"operator-1": "Ravi Kumar"}
    assert ok(await env.get("/people", viewer, id="viewer-1")) == {}  # reading keeps nothing
    assert (await env.get("/people", viewer)).status_code == 422
