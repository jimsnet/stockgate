from __future__ import annotations

import base64
import json
import os
from decimal import Decimal
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from wms_commerce import einvoice
from wms_commerce.einvoice_portal import (
    AUTH_PATH,
    INVOICE_PATH,
    Credentials,
    NicPortal,
    PortalError,
    Registration,
    aes_decrypt,
    aes_encrypt,
)
from wms_commerce.einvoice_state import EWAY_REQUESTED, IRN_REQUESTED

from .helpers import GSTIN_WH1, GSTIN_WH2, Env, envelope, ok, problem
from .test_customer_orders import DISPATCHED, dispatch
from .test_sales_invoices import invoice, issue, started

CREDENTIALS = {"client_id": "AAACL", "client_secret": "s3cret", "username": "api_user", "password": "pw"}
IRN = "a" * 64


async def posted(env: Env, number: str, bolts: str, distance: int | None = 120) -> dict[str, Any]:
    order = await started(env)
    sent = dispatch(order, number, BOLT=bolts)
    sent["transport"] = {"vehicle_number": "MH12AB1234", "distance_km": distance}
    await env.event(DISPATCHED, sent)
    return sent


async def run(env: Env, event_type: str) -> None:
    """Hands the newest outbox command to the e-invoice consumer."""
    command = (await env.outbox(event_type))[-1]
    assert command["topic"] == "wms.commerce.commands"
    await env.event(event_type, {k: v for k, v in command.items() if k.endswith("_id")}, actor="accounts-1")


async def test_off_json_download_manual_irn_and_irn_cancel(env: Env) -> None:
    sent = await posted(env, "DN-000001", "60")
    draft = await invoice(env, sent)
    problem(await env.get(f"/sales-invoices/{draft['id']}/irp-json", env.accounts), 409, "INVALID_STATUS")
    inv = await issue(env, draft)
    assert inv["einvoice_status"] == "not_configured"
    assert await env.outbox(IRN_REQUESTED) == []
    eway = ok(await env.get(f"/dispatches/{sent['id']}/eway"))
    assert (eway["value"], eway["threshold"], eway["eway_status"]) == ("849.60", "50000.00", "not_applicable")

    download = await env.get(f"/sales-invoices/{inv['id']}/irp-json", env.accounts)
    assert 'filename="INV-2627-00001.json"' in download.headers["content-disposition"]
    document = ok(download)
    assert document["Version"] == "1.1"
    assert document["DocDtls"] == {"Typ": "INV", "No": "INV/2627/00001", "Dt": "09/10/2026"}
    assert document["SellerDtls"]["Gstin"] == GSTIN_WH1
    assert document["BuyerDtls"]["Gstin"] == "27AAACH1234B1Z2"
    assert [i["HsnCd"] for i in document["ItemList"]] == ["7318"]
    assert document["ValDtls"]["TotInvVal"] == 850.0
    problem(await env.get(f"/sales-invoices/{inv['id']}/irp-json", env.viewer), 403, "ROLE_NOT_ALLOWED")

    irn = {"irn": IRN.upper(), "ack_no": "112610000000001", "ack_date": "2026-10-09T13:00:00Z"}
    problem(
        await env.post(f"/sales-invoices/{inv['id']}/irn", {**irn, "irn": "short"}, env.accounts),
        422,
        "VALIDATION_ERROR",
    )
    inv = ok(await env.post(f"/sales-invoices/{inv['id']}/irn", irn, env.accounts))
    assert (inv["einvoice_status"], inv["irn"], inv["ack_no"]) == ("registered", IRN, "112610000000001")
    assert inv["history"][-1]["action"] == "irn_entered"
    problem(
        await env.post(f"/sales-invoices/{inv['id']}/irn", irn, env.accounts), 409, "EINVOICE_NOT_EXPECTED"
    )
    problem(
        await env.post(f"/sales-invoices/{inv['id']}/cancel", {"reason": "x"}, env.accounts),
        409,
        "EINVOICE_REGISTERED",
    )

    # an IRN is cancelled on the portal within 24 hours; after that only a credit note will do
    late = await issue(env, await invoice(env, await posted(env, "DN-000002", "10")))
    problem(
        await env.post(f"/sales-invoices/{late['id']}/irn", {**irn, "ack_no": "2"}, env.accounts),
        409,
        "IRN_IN_USE",
    )
    old = {"irn": "b" * 64, "ack_no": "2", "ack_date": "2026-01-01T00:00:00Z"}
    ok(await env.post(f"/sales-invoices/{late['id']}/irn", old, env.accounts))
    problem(
        await env.post(f"/sales-invoices/{late['id']}/irn-cancelled", {"reason": "Wrong"}, env.accounts),
        409,
        "IRN_CANCEL_WINDOW",
    )
    inv = ok(await env.post(f"/sales-invoices/{inv['id']}/irn-cancelled", {"reason": "Wrong"}, env.accounts))
    assert inv["einvoice_status"] == "cancelled"
    inv = ok(await env.post(f"/sales-invoices/{inv['id']}/cancel", {"reason": "Wrong"}, env.accounts))
    assert inv["status"] == "cancelled"

    # e-way bills made on the portal by hand
    manual = {"eway_bill_no": "331000000099", "eway_bill_date": "2026-10-09T13:05:00Z"}
    problem(await env.post(f"/dispatches/{sent['id']}/eway-bill", manual, env.sales), 403, "ROLE_NOT_ALLOWED")
    eway = ok(await env.post(f"/dispatches/{sent['id']}/eway-bill", manual, env.accounts))
    assert (eway["eway_status"], eway["eway_bill_no"]) == ("generated", "331000000099")
    problem(await env.post(f"/dispatches/{sent['id']}/eway-bill", manual, env.accounts), 409, "EWAY_EXISTS")
    problem(
        await env.post(f"/dispatches/{sent['id']}/eway-bill/retry", {}, env.accounts), 409, "EWAY_NOT_READY"
    )


async def test_settings_consumer_eway_and_dead_letter(env: Env) -> None:
    settings = ok(await env.get("/einvoice/settings", env.accounts))
    assert [(s["gstin"], s["configured"], s["enabled"], s["credentials"]) for s in settings] == [
        (GSTIN_WH1, False, False, "missing"),
        (GSTIN_WH2, False, False, "missing"),
    ]
    assert settings[0]["facilities"] == [{"code": "WH-01", "name": "Warehouse WH-01"}]
    on = {"enabled": True, "eway_enabled": True, "eway_threshold": "500"}
    path = f"/einvoice/settings/{GSTIN_WH1}"
    problem(await env.put(path, on, env.accounts), 403, "ROLE_NOT_ALLOWED")
    problem(await env.put("/einvoice/settings/07AAAAA0000A1Z5", on), 422, "UNKNOWN_GSTIN")
    problem(await env.put(path, on), 409, "EINVOICE_NO_CREDENTIALS")
    problem(await env.post(f"{path}/test"), 404, "EINVOICE_NOT_CONFIGURED")
    env.secrets.data = CREDENTIALS
    problem(await env.put(path, {**on, "mode": "production"}), 422, "EINVOICE_NO_URL")
    problem(await env.put(path, {**on, "enabled": False}), 422, "EWAY_NEEDS_IRN")
    saved = ok(await env.put(path, on))
    assert (saved["configured"], saved["base_url"], saved["credentials"], saved["version"]) == (
        True,
        "https://einv-apisandbox.nic.in",
        "present",
        1,
    )
    problem(await env.put(path, on, {**env.admin, "If-Match": '"7"'}), 412, "VERSION_MISMATCH")

    assert ok(await env.post(f"{path}/test"))["ok"] is True
    env.portal.fail = PortalError("EINVOICE_AUTH", "Invalid login credentials")
    failed = ok(await env.post(f"{path}/test"))
    assert (failed["ok"], failed["error"]["code"]) == (False, "EINVOICE_AUTH")

    # issuing a B2B invoice asks for its IRN; a portal outage is retried (and logged) before it succeeds
    sent = await posted(env, "DN-000001", "60")
    assert ok(await env.get(f"/dispatches/{sent['id']}/eway"))["eway_status"] == "not_configured"
    inv = await issue(env, await invoice(env, sent))
    assert inv["einvoice_status"] == "pending"
    problem(
        await env.post(f"/sales-invoices/{inv['id']}/cancel", {"reason": "x"}, env.accounts),
        409,
        "EINVOICE_REGISTERED",
    )
    env.portal.fail = PortalError("EINVOICE_UNAVAILABLE", "503", retryable=True)
    with pytest.raises(PortalError):
        await run(env, IRN_REQUESTED)
    assert ok(await env.get(f"/sales-invoices/{inv['id']}"))["einvoice_status"] == "pending"
    await run(env, IRN_REQUESTED)
    inv = ok(await env.get(f"/sales-invoices/{inv['id']}"))
    assert (inv["einvoice_status"], inv["irn"], inv["ack_no"], inv["signed_qr"]) == (
        "registered",
        f"{1:064x}",
        "112610000000001",
        "signed-qr-1",
    )
    assert env.portal.invoices[0]["DocDtls"]["No"] == "INV/2627/00001"
    await run(env, IRN_REQUESTED)  # a repeated command changes nothing
    assert len(env.portal.invoices) == 1

    # the registered invoice's dispatch is over the threshold: its e-way bill is made by IRN
    assert ok(await env.get(f"/dispatches/{sent['id']}/eway"))["eway_status"] == "pending"
    await run(env, EWAY_REQUESTED)
    assert env.portal.eways == [
        {"Irn": f"{1:064x}", "Distance": 120, "TransMode": "1", "VehNo": "MH12AB1234", "VehType": "R"}
    ]
    eway = ok(await env.get(f"/dispatches/{sent['id']}/eway", env.viewer))
    assert (eway["eway_status"], eway["eway_bill_no"]) == ("generated", "331000000001")

    # a rejection needs a person: the invoice fails with the portal's reason and can be sent again
    other = await issue(env, await invoice(env, await posted(env, "DN-000002", "10", distance=None)))
    env.portal.fail = PortalError("2172", "Buyer GSTIN is not active")
    await run(env, IRN_REQUESTED)
    other = ok(await env.get(f"/sales-invoices/{other['id']}"))
    assert (other["einvoice_status"], other["einvoice_error"]["code"]) == ("failed", "2172")
    other = ok(await env.post(f"/sales-invoices/{other['id']}/einvoice/retry", {}, env.accounts))
    assert other["einvoice_status"] == "pending"
    assert len(await env.outbox(IRN_REQUESTED)) == 3

    # retries used up: the dead-letter hook marks it failed for an admin to look at
    command = (await env.outbox(IRN_REQUESTED))[-1]
    async with env.db.session() as session:
        await einvoice.on_dead_letter(
            session, envelope(IRN_REQUESTED, {"invoice_id": command["invoice_id"]}), "Timed out"
        )
    other = ok(await env.get(f"/sales-invoices/{other['id']}"))
    assert (other["einvoice_status"], other["einvoice_error"]["code"]) == ("failed", "EINVOICE_UNAVAILABLE")

    log = ok(await env.get("/einvoice/deliveries", env.accounts))
    assert [(d["kind"], d["status"]) for d in reversed(log["items"])] == [
        ("test", "sent"),
        ("test", "failed"),
        ("irn", "failed"),
        ("irn", "sent"),
        ("eway", "sent"),
        ("irn", "failed"),
        ("irn", "dead_letter"),
    ]
    assert ok(await env.get("/einvoice/deliveries", env.accounts, kind="eway"))["total"] == 1
    problem(await env.get("/einvoice/deliveries", env.viewer), 403, "ROLE_NOT_ALLOWED")

    # switched off: new invoices wait for a manual IRN again
    ok(await env.put(path, {"enabled": False}))
    third = await issue(env, await invoice(env, await posted(env, "DN-000003", "5")))
    assert third["einvoice_status"] == "not_configured"


async def test_nic_portal_encryption_round_trip() -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    sek = os.urandom(32)
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        body = json.loads(request.content)
        if request.url.path == AUTH_PATH:
            plain = json.loads(key.decrypt(base64.b64decode(body["Data"]), padding.PKCS1v15()))
            assert (plain["UserName"], plain["Password"], plain["ForceRefreshAccessToken"]) == (
                "u",
                "p",
                False,
            )
            app_key = base64.b64decode(plain["AppKey"])
            data = {"AuthToken": "token-1", "Sek": aes_encrypt(app_key, sek), "TokenExpiry": "2026-10-10"}
            return httpx.Response(200, json={"Status": 1, "Data": data})
        assert request.headers["AuthToken"] == "token-1"
        assert request.headers["Gstin"] == GSTIN_WH1
        document = json.loads(aes_decrypt(sek, body["Data"]))
        if document["DocDtls"]["No"] == "DUP":
            info = [{"InfCd": "DUPIRN", "Desc": {"Irn": IRN, "AckNo": 1, "AckDt": "2026-10-09 18:30:00"}}]
            return httpx.Response(
                200, json={"Status": 0, "ErrorDetails": [{"ErrorCode": "2150"}], "InfoDtls": info}
            )
        result = {"Irn": IRN, "AckNo": 2, "AckDt": "2026-10-09 18:30:00", "SignedQRCode": "qr"}
        return httpx.Response(200, json={"Status": 1, "Data": aes_encrypt(sek, json.dumps(result).encode())})

    reg = Registration(GSTIN_WH1, "nic_irp", None, "sandbox", True, False, Decimal(0), None)
    credentials = Credentials("cid", "csecret", "u", "p", public)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle), base_url=reg.base_url or "") as http:
        portal = NicPortal(reg, credentials, 5.0, http=http)
        answer = await portal.register_invoice({"DocDtls": {"No": "INV/1"}})
        assert (answer["Irn"], answer["AckNo"]) == (IRN, 2)
        duplicate = await portal.register_invoice({"DocDtls": {"No": "DUP"}})
        assert (duplicate["Irn"], duplicate["Duplicate"]) == (IRN, True)
    assert seen == [AUTH_PATH, INVOICE_PATH, INVOICE_PATH]

    with pytest.raises(PortalError) as missing:
        Credentials.from_secret({"client_id": "x"}, GSTIN_WH1)
    assert missing.value.code == "EINVOICE_NO_CREDENTIALS"
    with pytest.raises(PortalError) as no_key:
        NicPortal(reg, Credentials("cid", "csecret", "u", "p", None), 5.0)
    assert no_key.value.code == "EINVOICE_NO_CREDENTIALS"
