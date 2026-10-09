"""Customers and the commercial fields of suppliers, SKUs and facilities, against a real PostgreSQL."""

from __future__ import annotations

from typing import Any

from helpers import OTHER_TENANT, Env

MUMBAI = {
    "line1": "1 Marine Drive",
    "city": "Mumbai",
    "region": "27",
    "postal_code": "400001",
    "country": "in",
}


async def customer(env: Env, code: str, **extra: Any) -> dict[str, Any]:
    response = await env.post("/customers", {"code": code, "name": f"{code} Pvt Ltd", **extra})
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_create_read_list_and_patch_customers(env: Env) -> None:
    home = await customer(
        env,
        "homeco",
        tax_id="27aaach1234b1z2",
        billing_address=MUMBAI,
        currency="inr",
        payment_terms_days=15,
        credit_limit="50000.00",
    )
    assert home["code"] == "HOMECO"
    assert home["tax_id"] == "27AAACH1234B1Z2"
    assert home["billing_address"]["country"] == "IN"
    assert home["shipping_address"] is None
    assert (home["currency"], home["credit_limit"]) == ("INR", "50000.00")

    got = await env.get(f"/customers/{home['id']}", env.auth(["viewer"]))
    assert got.json() == home
    assert [c["code"] for c in (await env.get("/customers", q="27AAACH")).json()["items"]] == ["HOMECO"]

    taken = await env.post("/customers", {"code": "HomeCo", "name": "Again"})
    assert (taken.status_code, taken.json()["code"]) == (409, "CUSTOMER_CODE_TAKEN")
    other = env.auth(["tenant_admin"], tenant_id=OTHER_TENANT)
    assert (await env.get("/customers", other)).json()["total"] == 0

    ship = {**MUMBAI, "region": "29", "city": "Bengaluru"}
    patched = await env.patch(f"/customers/{home['id']}", {"shipping_address": ship, "credit_limit": None})
    assert patched.status_code == 200, patched.text
    assert patched.json()["shipping_address"]["region"] == "29"
    assert patched.json()["credit_limit"] is None
    assert patched.json()["version"] == 2
    unchanged = await env.patch(f"/customers/{home['id']}", {"shipping_address": ship})
    assert unchanged.json()["version"] == 2

    events = await env.rows(
        "SELECT event_type FROM catalog.outbox WHERE event_type LIKE 'catalog.customer_%' "
        "ORDER BY occurred_at"
    )
    assert [e["event_type"] for e in events] == ["catalog.customer_created", "catalog.customer_updated"]


async def test_sales_and_accounts_maintain_customers(env: Env) -> None:
    for role in ("sales", "accounts", "supervisor"):
        made = await env.post("/customers", {"code": f"C-{role}", "name": role}, env.auth([role]))
        assert made.status_code == 201, made.text
    for role in ("operator", "purchasing", "viewer"):
        assert (await env.post("/customers", {"code": "X", "name": "X"}, env.auth([role]))).status_code == 403
    assert (await env.get("/customers", env.auth(["purchasing"]))).status_code == 200


async def test_suppliers_carry_tax_and_address(env: Env) -> None:
    made = await env.post(
        "/suppliers",
        {
            "code": "ACME",
            "name": "Acme",
            "tax_id": "27AAACA1234A1Z5",
            "address": MUMBAI,
            "payment_terms_days": 30,
        },
        env.auth(["purchasing"]),
    )
    assert made.status_code == 201, made.text
    assert made.json()["address"]["region"] == "27"
    patched = await env.patch(f"/suppliers/{made.json()['id']}", {"address": None, "currency": "USD"})
    assert (patched.json()["address"], patched.json()["currency"]) == (None, "USD")
    bad = await env.post("/suppliers", {"code": "B", "name": "B", "currency": "rupees"})
    assert bad.status_code == 422


async def test_skus_carry_tax_category_hsn_and_prices(env: Env) -> None:
    made = await env.post(
        "/skus",
        {
            "sku_code": "WIDGET",
            "name": "Widget",
            "tracking_mode": "lot_quantity",
            "base_uom_code": "EA",
            "item_type": "finished",
            "tax_category": "gst18",
            "hsn_code": "8479",
            "sale_price": "250.5",
        },
    )
    assert made.status_code == 201, made.text
    body = made.json()
    assert (body["tax_category"], body["hsn_code"], body["sale_price"]) == ("GST18", "8479", "250.5000")
    patched = await env.patch(f"/skus/{body['id']}", {"purchase_price": "120", "hsn_code": None})
    assert (patched.json()["purchase_price"], patched.json()["hsn_code"]) == ("120.0000", None)
    assert (
        await env.post(
            "/skus",
            {
                **{k: body[k] for k in ("name", "tracking_mode", "base_uom_code")},
                "sku_code": "X",
                "hsn_code": "12",
            },
        )
    ).status_code == 422


async def test_facilities_carry_tax_registration_and_address(env: Env) -> None:
    made = await env.post(
        "/facilities",
        {
            "code": "WH-09",
            "name": "Pune",
            "type": "warehouse",
            "tax_id": "27AAPFU0939F1ZV",
            "address": MUMBAI,
        },
    )
    assert made.status_code == 201, made.text
    assert (made.json()["tax_id"], made.json()["address"]["region"]) == ("27AAPFU0939F1ZV", "27")
    patched = await env.patch(f"/facilities/{made.json()['id']}", {"address": {**MUMBAI, "region": "29"}})
    assert patched.json()["address"]["region"] == "29"
    [event] = await env.rows(
        "SELECT payload FROM catalog.outbox WHERE event_type = 'catalog.facility_updated' "
        "ORDER BY occurred_at DESC LIMIT 1"
    )
    payload = event["payload"]["payload"]
    assert payload["address"]["region"] == "29"
