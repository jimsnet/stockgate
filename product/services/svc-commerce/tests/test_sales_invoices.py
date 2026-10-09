from __future__ import annotations

from typing import Any

from .helpers import AWAYCO, BOLT, HOMECO, WIDGET, Env, ok, problem
from .test_customer_orders import DISPATCHED, act, create, dispatch, order_body

ON = "2026-10-09"


async def started(env: Env, customer: str = HOMECO, **extra: Any) -> dict[str, Any]:
    order = await create(env, order_body(customer, **extra))
    order = await act(env, order, "confirm", env.sales)
    return await act(env, order, "start", env.sales)


async def invoice(env: Env, *dispatches: dict[str, Any], **extra: Any) -> dict[str, Any]:
    body = {"dispatch_ids": [d["id"] for d in dispatches], "invoice_date": ON, **extra}
    return ok(await env.post("/sales-invoices", body, env.accounts), 201)


async def issue(env: Env, inv: dict[str, Any]) -> dict[str, Any]:
    return ok(await env.post(f"/sales-invoices/{inv['id']}/issue", {}, env.accounts))


async def pay(env: Env, inv: dict[str, Any], amount: str) -> dict[str, Any]:
    body = {
        "direction": "in",
        "party_id": inv["customer_id"],
        "method": "bank_transfer",
        "reference": "UTR-1",
        "amount": amount,
        "allocations": [{"document_id": inv["id"], "amount": amount}],
    }
    return ok(await env.post("/payments", body, env.accounts), 201)


async def order_status(env: Env, order: dict[str, Any]) -> str:
    return str(ok(await env.get(f"/customer-orders/{order['id']}"))["status"])


async def test_invoices_from_dispatches_to_payment(env: Env) -> None:
    order = await started(env)
    first = dispatch(order, "DN-000001", BOLT="60")
    second = dispatch(order, "DN-000002", BOLT="40", WIDGET="10")
    await env.event(DISPATCHED, first)
    await env.event(DISPATCHED, second)
    open_ = ok(await env.get("/invoiceable-dispatches", customer_id=HOMECO))
    assert [(d["number"], len(d["lines"])) for d in open_] == [("DN-000001", 1), ("DN-000002", 2)]

    problem(
        await env.post("/sales-invoices", {"dispatch_ids": [first["id"]]}, env.sales), 403, "ROLE_NOT_ALLOWED"
    )
    one = await invoice(env, first)
    assert (one["number"], one["status"], one["place"]) == (None, "draft", "intra")
    # 60 bolts at 12.00 + 18 % = 849.60, rounded to whole rupees
    assert (one["subtotal"], one["tax_total"], one["round_off"], one["total"]) == (
        "720.00",
        "129.60",
        "0.40",
        "850.00",
    )
    assert [t["code"] for t in one["taxes"]] == ["CGST", "SGST"]
    assert one["due_date"] == "2026-10-24"  # the customer's 15 days
    assert one["orders"] == [{"id": order["id"], "number": "SO-000001", "customer_ref": "PO-7781"}]

    # a draft claims its goods: a second draft over both dispatches takes only what is left
    two = await invoice(env, first, second)
    assert [(line["dispatch_number"], line["sku_code"], line["quantity"]) for line in two["lines"]] == [
        ("DN-000002", "WIDGET", "10.000000"),
        ("DN-000002", "BOLT", "40.000000"),
    ]
    assert (two["subtotal"], two["tax_total"], two["round_off"], two["total"]) == (
        "2980.00",
        "536.40",
        "-0.40",
        "3516.00",
    )
    problem(
        await env.post("/sales-invoices", {"dispatch_ids": [first["id"]]}, env.accounts),
        409,
        "NOTHING_TO_INVOICE",
    )

    one = await issue(env, one)
    assert (one["number"], one["status"], one["einvoice_status"]) == (
        "INV/2627/00001",
        "issued",
        "not_configured",
    )
    assert await order_status(env, order) == "dispatched"
    two = await issue(env, two)
    assert two["number"] == "INV/2627/00002"
    assert await order_status(env, order) == "invoiced"
    assert (await env.outbox("commerce.customer_order_changed"))[-1]["status"] == "invoiced"
    kept = await env.rows("SELECT number, invoice_status FROM commerce.dispatches ORDER BY number")
    assert [r["invoice_status"] for r in kept] == ["invoiced", "invoiced"]
    assert ok(await env.get("/invoiceable-dispatches")) == []

    # payments received settle the invoices; the order closes once all are paid
    pay_one = await pay(env, one, "850.00")
    assert pay_one["number"] == "RCPT-000001"
    assert ok(await env.get(f"/sales-invoices/{one['id']}"))["status"] == "paid"
    assert await order_status(env, order) == "invoiced"
    pay_two = await pay(env, two, "3516.00")
    assert await order_status(env, order) == "closed"
    ok(await env.post(f"/payments/{pay_two['id']}/cancel", {"reason": "Bounced"}, env.accounts))
    assert ok(await env.get(f"/sales-invoices/{two['id']}"))["status"] == "issued"
    assert await order_status(env, order) == "invoiced"
    ageing = ok(await env.get("/payments/ageing", direction="in", as_of="2026-11-30"))
    assert [(r["party_code"], r["days_31_60"], r["total"]) for r in ageing["rows"]] == [
        ("HOMECO", "3516.00", "3516.00")
    ]

    problem(
        await env.post(f"/sales-invoices/{one['id']}/cancel", {"reason": "x"}, env.accounts),
        409,
        "INVALID_STATUS",
    )
    two = ok(await env.post(f"/sales-invoices/{two['id']}/cancel", {"reason": "Wrong price"}, env.accounts))
    assert two["status"] == "cancelled"
    assert await order_status(env, order) == "dispatched"
    assert [d["number"] for d in ok(await env.get("/invoiceable-dispatches"))] == ["DN-000002"]
    assert [h["action"] for h in two["history"]] == [
        "create",
        "issue",
        "payment",
        "payment_cancelled",
        "cancel",
    ]


async def test_one_customer_one_facility_and_exports(env: Env) -> None:
    home = await started(env)
    away = await started(env, AWAYCO, lines=[{"sku_id": WIDGET, "quantity": "4"}])
    home_dn = dispatch(home, "DN-000001", BOLT="100")
    away_dn = dispatch(away, "DN-000002", WIDGET="4")
    await env.event(DISPATCHED, home_dn)
    await env.event(DISPATCHED, away_dn)
    response = await env.post(
        "/sales-invoices", {"dispatch_ids": [home_dn["id"], away_dn["id"]]}, env.accounts
    )
    problem(response, 422, "INVOICE_MIXED_CUSTOMERS")
    response = await env.post("/sales-invoices", {"dispatch_ids": [home_dn["id"], BOLT]}, env.accounts)
    problem(response, 422, "DISPATCH_NOT_FOUND")

    away_inv = await issue(env, await invoice(env, away_dn))
    assert (away_inv["place"], [t["code"] for t in away_inv["taxes"]]) == ("inter", ["IGST"])
    assert away_inv["total"] == "1180.00"
    # unpaid invoices count against the customer's credit
    small = await create(env, order_body(AWAYCO, lines=[{"sku_id": WIDGET, "quantity": "1"}]))
    small = await act(env, small, "confirm", env.sales)
    assert small["credit"]["exposure"] == "1180.00"
    await issue(env, await invoice(env, home_dn))

    window = {"from": "2026-10-01", "to": "2026-10-31"}
    csv = await env.client.get("/api/commerce/v1/exports/invoices.csv", params=window, headers=env.accounts)
    assert csv.status_code == 200, csv.text
    assert csv.headers["content-type"].startswith("text/csv")
    rows = csv.text.lstrip("\ufeff").splitlines()
    assert rows[0].startswith("number,date,status,customer_code")
    assert [r.split(",")[0] for r in rows[1:]] == ["INV/2627/00001", "INV/2627/00002"]

    gstr = await env.client.get("/api/commerce/v1/exports/gstr1.csv", params=window, headers=env.accounts)
    lines = [line.split(",") for line in gstr.text.lstrip("\ufeff").splitlines()[1:]]
    b2b = [line for line in lines if line[0] == "b2b"]
    assert [(line[2], line[4], line[7], line[13], line[14], line[15]) for line in b2b] == [
        ("29AAACH1234B1Z2", "INV/2627/00001", "29", "1000.00", "180.00", "0.00"),
        ("27AAACH1234B1Z2", "INV/2627/00002", "27", "1200.00", "0.00", "108.00"),
    ]
    hsn = [line for line in lines if line[0] == "hsn"]
    assert [(line[9], line[10], line[11], line[13]) for line in hsn] == [("7318", "EA", "104", "2200.00")]

    viewer = await env.client.get("/api/commerce/v1/exports/gstr1.csv", params=window, headers=env.viewer)
    assert viewer.status_code == 403
    too_long = await env.client.get(
        "/api/commerce/v1/exports/bills.csv",
        params={"from": "2025-01-01", "to": "2026-10-31"},
        headers=env.accounts,
    )
    assert too_long.json()["code"] == "RANGE_TOO_LONG"
