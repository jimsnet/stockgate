from __future__ import annotations

from typing import Any

from .helpers import ACME, BOLT, FARCO, FLOUR, WH1, Env, ok, problem


async def received_order(env: Env, *, accepted: str = "95", supplier: str = ACME) -> dict[str, Any]:
    """An approved and sent order: 100 bolts (95 accepted, 5 rejected) and 12.5 kg flour, all received."""
    ok(await env.put("/settings", {"po_approval_threshold": "100000", "price_tolerance_pct": "5"}, env.admin))
    body = {
        "supplier_id": supplier,
        "facility_id": WH1,
        "lines": [
            {"sku_id": BOLT, "quantity": "100"},
            {"sku_id": FLOUR, "quantity": "12.5", "unit_price": "42"},
        ],
    }
    po = ok(await env.post("/purchase-orders", body, env.purchasing), 201)
    ok(await env.post(f"/purchase-orders/{po['id']}/submit", headers=env.purchasing))
    ok(await env.post(f"/purchase-orders/{po['id']}/send", headers=env.purchasing))
    bolt, flour = po["lines"]
    rejected = str(100 - int(accepted))
    await env.event(
        "workflow.po_line_progress",
        {
            "purchase_order_id": po["id"],
            "lines": [
                {"po_line_id": bolt["id"], "received": "100", "accepted": accepted, "rejected": rejected},
                {"po_line_id": flour["id"], "received": "12.5", "accepted": "12.5", "rejected": "0"},
            ],
        },
        actor="clerk-1",
    )
    return ok(await env.get(f"/purchase-orders/{po['id']}"))


def bill(po: dict[str, Any], invoice_no: str = "ACME/101", **extra: Any) -> dict[str, Any]:
    bolt, flour = po["lines"]
    body: dict[str, Any] = {
        "purchase_order_id": po["id"],
        "supplier_invoice_no": invoice_no,
        "supplier_invoice_date": "2026-10-05",
        "lines": [
            {"po_line_id": bolt["id"], "quantity": "95"},
            {"po_line_id": flour["id"], "quantity": "12.5"},
        ],
    }
    return {**body, **extra}


async def approved_bill(
    env: Env, po: dict[str, Any], invoice_no: str = "ACME/101", **extra: Any
) -> dict[str, Any]:
    created = ok(await env.post("/supplier-bills", bill(po, invoice_no, **extra), env.purchasing), 201)
    ok(await env.post(f"/supplier-bills/{created['id']}/match", headers=env.purchasing))
    return ok(await env.post(f"/supplier-bills/{created['id']}/approve", headers=env.accounts))


async def test_a_matching_bill_is_approved_and_closes_the_order(env: Env) -> None:
    po = await received_order(env)
    assert po["status"] == "received" and po["lines"][0]["billable_qty"] == "95.000000"
    draft = ok(await env.post("/supplier-bills", bill(po), env.purchasing), 201)
    assert draft["number"] == "BILL-000001" and draft["status"] == "draft"
    assert (draft["purchase_order_number"], draft["supplier_code"], draft["currency"]) == (
        po["number"],
        "ACME",
        "INR",
    )
    # prices and categories default to the order's; tax as of the supplier's invoice date
    assert [line["unit_price"] for line in draft["lines"]] == ["10.0000", "42.0000"]
    assert (draft["subtotal"], draft["tax_total"], draft["total"]) == ("1475.00", "197.26", "1672.26")
    assert (draft["due_date"], draft["outstanding"]) == ("2026-11-04", "1672.26")

    matched = ok(await env.post(f"/supplier-bills/{draft['id']}/match", headers=env.purchasing))
    assert matched["status"] == "matched" and matched["exception_count"] == 0
    line = matched["lines"][0]
    assert (line["match_status"], line["issues"], line["accepted_qty"], line["order_price"]) == (
        "ok", [], "95.000000", "10.0000"
    )  # fmt: skip
    # the clerk who entered it cannot approve payment of it (purchasing is not accounts anyway)
    problem(
        await env.post(f"/supplier-bills/{draft['id']}/approve", headers=env.purchasing),
        403,
        "ROLE_NOT_ALLOWED",
    )
    approved = ok(await env.post(f"/supplier-bills/{draft['id']}/approve", headers=env.accounts))
    assert approved["status"] == "approved" and approved["approved_by"] == "accounts-1"
    assert [h["action"] for h in approved["history"]] == ["create", "match", "approve"]

    after = ok(await env.get(f"/purchase-orders/{po['id']}"))
    assert after["status"] == "closed" and after["closed_at"]
    assert [line["billed_qty"] for line in after["lines"]] == ["95.000000", "12.500000"]
    assert after["lines"][0]["billable_qty"] == "0.000000"


async def test_exceptions_need_an_approver_and_a_reason(env: Env) -> None:
    po = await received_order(env)
    bolt = po["lines"][0]
    # 100 billed but 95 accepted, 11.00 against 10.00 (+5 % allowed), and a different category
    body = bill(
        po, lines=[{"po_line_id": bolt["id"], "quantity": "100", "unit_price": "11", "tax_category": "GST5"}]
    )
    created = ok(await env.post("/supplier-bills", body, env.purchasing), 201)
    exception = ok(await env.post(f"/supplier-bills/{created['id']}/match", headers=env.purchasing))
    assert exception["status"] == "exception" and exception["exception_count"] == 1
    assert exception["lines"][0]["issues"] == [
        "price_above_order",
        "quantity_not_accepted",
        "tax_category_differs",
    ]

    path = f"/supplier-bills/{created['id']}/approve"
    problem(await env.post(path, {"reason": "ok"}, env.accounts), 403, "ROLE_NOT_ALLOWED")
    problem(await env.post(path, headers=env.supervisor), 422, "REASON_REQUIRED")
    overridden = ok(await env.post(path, {"reason": "Price rise agreed by phone"}, env.supervisor))
    assert (
        overridden["status"] == "approved" and overridden["override_reason"] == "Price rise agreed by phone"
    )

    # what the first bill claims is no longer billable on a second one
    second = ok(
        await env.post(
            "/supplier-bills",
            bill(po, "ACME/102", lines=[{"po_line_id": bolt["id"], "quantity": "1"}]),
            env.purchasing,
        ),
        201,
    )
    matched = ok(await env.post(f"/supplier-bills/{second['id']}/match", headers=env.purchasing))
    assert matched["status"] == "exception"
    assert (matched["lines"][0]["issues"], matched["lines"][0]["billed_elsewhere_qty"]) == (
        ["quantity_not_accepted"], "100.000000"
    )  # fmt: skip
    reopened = ok(await env.post(f"/supplier-bills/{second['id']}/reopen", headers=env.purchasing))
    assert reopened["status"] == "draft" and reopened["lines"][0]["match_status"] is None


async def test_a_matched_bill_is_rechecked_on_approval(env: Env) -> None:
    po = await received_order(env)
    first = ok(await env.post("/supplier-bills", bill(po), env.purchasing), 201)
    ok(await env.post(f"/supplier-bills/{first['id']}/match", headers=env.purchasing))
    # QC then rejects more of the bolts than when the bill was matched
    bolt, flour = po["lines"]
    await env.event(
        "workflow.po_line_progress",
        {
            "purchase_order_id": po["id"],
            "lines": [{"po_line_id": bolt["id"], "received": "100", "accepted": "90", "rejected": "10"}],
        },
        actor="clerk-1",
    )
    path = f"/supplier-bills/{first['id']}/approve"
    problem(await env.post(path, headers=env.accounts), 409, "BILL_MATCH_CHANGED")
    assert ok(await env.get(f"/supplier-bills/{first['id']}"))["status"] == "matched"
    del flour


async def test_entry_rules(env: Env) -> None:
    draft_po = ok(
        await env.post(
            "/purchase-orders",
            {"supplier_id": ACME, "facility_id": WH1, "lines": [{"sku_id": BOLT, "quantity": "1"}]},
            env.purchasing,
        ),
        201,
    )
    body = {
        "purchase_order_id": draft_po["id"],
        "supplier_invoice_no": "X1",
        "supplier_invoice_date": "2026-10-05",
        "lines": [{"po_line_id": draft_po["lines"][0]["id"], "quantity": "1"}],
    }
    problem(await env.post("/supplier-bills", body, env.purchasing), 409, "PURCHASE_ORDER_NOT_BILLABLE")
    po = await received_order(env)
    body["purchase_order_id"] = po["id"]
    problem(await env.post("/supplier-bills", body, env.purchasing), 422, "PO_LINE_NOT_FOUND")
    repeated = bill(po, lines=[{"po_line_id": po["lines"][0]["id"], "quantity": "1"}] * 2)
    problem(await env.post("/supplier-bills", repeated, env.purchasing), 422, "PO_LINE_REPEATED")
    problem(await env.post("/supplier-bills", bill(po, lines=[]), env.purchasing), 422, "VALIDATION_ERROR")
    problem(await env.post("/supplier-bills", bill(po), env.sales), 403, "ROLE_NOT_ALLOWED")

    first = ok(await env.post("/supplier-bills", bill(po), env.accounts), 201)
    problem(
        await env.post("/supplier-bills", bill(po, "acme/101"), env.purchasing),
        409,
        "DUPLICATE_SUPPLIER_INVOICE",
    )
    # editing keeps its own number; only drafts are edited
    edited = ok(
        await env.put(f"/supplier-bills/{first['id']}", bill(po, due_date="2026-12-01"), env.purchasing)
    )
    assert edited["due_date"] == "2026-12-01" and edited["version"] == first["version"] + 1
    ok(await env.post(f"/supplier-bills/{first['id']}/match", headers=env.purchasing))
    problem(await env.put(f"/supplier-bills/{first['id']}", bill(po), env.purchasing), 409, "INVALID_STATUS")

    # cancelling an approved bill reopens the order's billing
    approved = ok(await env.post(f"/supplier-bills/{first['id']}/approve", headers=env.supervisor))
    assert ok(await env.get(f"/purchase-orders/{po['id']}"))["status"] == "closed"
    cancelled = ok(
        await env.post(f"/supplier-bills/{approved['id']}/cancel", {"reason": "Wrong PO"}, env.purchasing)
    )
    assert cancelled["status"] == "cancelled"
    reopened = ok(await env.get(f"/purchase-orders/{po['id']}"))
    assert reopened["status"] == "received" and reopened["lines"][0]["billed_qty"] == "0.000000"
    # a cancelled bill frees its supplier invoice number
    ok(await env.post("/supplier-bills", bill(po), env.purchasing), 201)


async def test_payments_are_allocated_and_released(env: Env) -> None:
    po = await received_order(env)
    first = await approved_bill(env, po)  # 1672.26
    payment = {"direction": "out", "party_id": ACME, "method": "bank_transfer", "reference": "UTR123"}
    problem(
        await env.post("/payments", {**payment, "amount": "100"}, env.purchasing), 403, "ROLE_NOT_ALLOWED"
    )
    too_much = {**payment, "amount": "100", "allocations": [{"document_id": first["id"], "amount": "150"}]}
    problem(await env.post("/payments", too_much, env.accounts), 422, "OVER_ALLOCATED")
    over_balance = {
        **payment,
        "amount": "5000",
        "allocations": [{"document_id": first["id"], "amount": "2000"}],
    }
    problem(await env.post("/payments", over_balance, env.accounts), 422, "ALLOCATION_EXCEEDS_BALANCE")
    other_party = {
        **payment,
        "party_id": FARCO,
        "amount": "10",
        "allocations": [{"document_id": first["id"], "amount": "10"}],
    }
    problem(await env.post("/payments", other_party, env.accounts), 422, "ALLOCATION_PARTY_MISMATCH")

    part = {**payment, "amount": "1000", "allocations": [{"document_id": first["id"], "amount": "600"}]}
    paid = ok(await env.post("/payments", part, env.accounts), 201)
    assert paid["number"] == "PAY-000001" and paid["status"] == "posted"
    assert (paid["allocated"], paid["unallocated"]) == ("600.00", "400.00")
    assert paid["allocations"][0]["document_number"] == first["number"]
    billed = ok(await env.get(f"/supplier-bills/{first['id']}"))
    assert (billed["status"], billed["paid_amount"], billed["outstanding"]) == (
        "partially_paid",
        "600.00",
        "1072.26",
    )
    assert billed["payments"][0]["number"] == "PAY-000001"
    problem(await env.post(f"/supplier-bills/{first['id']}/cancel", {"reason": "x"}, env.purchasing), 409,
            "INVALID_STATUS")  # fmt: skip

    # the rest on account is allocated later
    rest = ok(
        await env.post(
            f"/payments/{paid['id']}/allocate",
            {"allocations": [{"document_id": first["id"], "amount": "400"}]},
            env.accounts,
        )
    )
    assert rest["unallocated"] == "0.00"
    second = ok(await env.post("/payments", {**payment, "amount": "672.26", "allocations": [
        {"document_id": first["id"], "amount": "672.26"}]}, env.accounts), 201)  # fmt: skip
    assert ok(await env.get(f"/supplier-bills/{first['id']}"))["status"] == "paid"
    problem(
        await env.post(
            "/payments",
            {**payment, "amount": "1", "allocations": [{"document_id": first["id"], "amount": "1"}]},
            env.accounts,
        ),
        409,
        "DOCUMENT_NOT_PAYABLE",
    )

    cancelled = ok(await env.post(f"/payments/{second['id']}/cancel", {"reason": "Bounced"}, env.accounts))
    assert cancelled["status"] == "cancelled"
    after = ok(await env.get(f"/supplier-bills/{first['id']}"))
    assert (after["status"], after["paid_amount"]) == ("partially_paid", "1000.00")
    assert [p["number"] for p in after["payments"]] == ["PAY-000001", "PAY-000001"]
    ok(await env.post(f"/payments/{paid['id']}/cancel", {"reason": "Reversed"}, env.accounts))
    assert ok(await env.get(f"/supplier-bills/{first['id']}"))["status"] == "approved"

    listed = ok(await env.get("/payments", direction="out", status="posted"))
    assert listed["total"] == 0
    assert ok(await env.get("/payments", q="utr123"))["total"] == 2
    problem(await env.post("/payments", {**payment, "direction": "in", "amount": "1"}, env.accounts), 422,
            "DIRECTION_NOT_SUPPORTED")  # fmt: skip


async def test_ageing_and_overdue_bills(env: Env) -> None:
    po = await received_order(env)
    bolt, flour = po["lines"]
    await approved_bill(env, po, lines=[{"po_line_id": bolt["id"], "quantity": "95"}], due_date="2026-09-01")
    await approved_bill(
        env, po, "ACME/102", lines=[{"po_line_id": flour["id"], "quantity": "12.5"}], due_date="2026-11-30"
    )
    ok(
        await env.post(
            "/payments",
            {"direction": "out", "party_id": ACME, "method": "cash", "amount": "50"},
            env.accounts,
        ),
        201,
    )
    ageing = ok(await env.get("/payments/ageing", direction="out", as_of="2026-10-09"))
    (row,) = ageing["rows"]
    assert (row["party_code"], row["currency"]) == ("ACME", "INR")
    # 1121.00 is 38 days late; 551.26 is not due yet
    assert (row["not_due"], row["days_31_60"], row["total"], row["on_account"]) == (
        "551.26",
        "1121.00",
        "1672.26",
        "50.00",
    )
    overdue = ok(await env.get("/supplier-bills", overdue="true"))
    assert [b["supplier_invoice_no"] for b in overdue["items"]] == ["ACME/101"]
    assert ok(await env.get("/supplier-bills", q="acme/102"))["total"] == 1
    assert (
        ok(await env.get("/supplier-bills", purchase_order_id=po["id"], sort="-total"))["items"][0]["total"]
        == "1121.00"
    )
