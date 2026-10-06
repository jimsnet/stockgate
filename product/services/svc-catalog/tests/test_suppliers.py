"""Suppliers and their QR profiles through the API, against a real PostgreSQL."""

from __future__ import annotations

from typing import Any

from helpers import OTHER_TENANT, Env

GS1_SCAN = "(01)09506000134352(17)270331(11)260915(10)LOT-7(21)S1(37)24"


async def supplier(env: Env, code: str, **extra: Any) -> dict[str, Any]:
    response = await env.post("/suppliers", {"code": code, "name": f"{code} Ltd", **extra})
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_create_read_and_list_suppliers(env: Env) -> None:
    acme = await supplier(
        env, "acme", email="sales@acme.example", phone="+91 22 1234 5678", qr_profile={"parser": "gs1"}
    )
    assert acme["code"] == "ACME"
    assert acme["qr_profile"] == {"parser": "gs1", "identity": "auto"}
    plain = await supplier(env, "BOLT")
    assert plain["qr_profile"] == {"parser": "opaque"}
    assert plain["email"] is None

    got = await env.get(f"/suppliers/{acme['id']}", env.auth(["viewer"]))
    assert got.json() == acme and got.headers["ETag"] == '"1"'
    page = (await env.get("/suppliers", q="acm")).json()
    assert [s["code"] for s in page["items"]] == ["ACME"]

    taken = await env.post("/suppliers", {"code": "Acme", "name": "Again"})
    assert (taken.status_code, taken.json()["code"]) == (409, "SUPPLIER_CODE_TAKEN")
    other = env.auth(["tenant_admin"], tenant_id=OTHER_TENANT)
    assert (await env.get("/suppliers", other)).json()["total"] == 0
    assert (await env.get(f"/suppliers/{acme['id']}", other)).json()["code"] == "SUPPLIER_NOT_FOUND"

    events = await env.scalar(
        "SELECT count(*) FROM catalog.outbox WHERE event_type = 'catalog.supplier_created'"
    )
    assert events == 2


async def test_supervisors_maintain_suppliers_and_operators_only_parse(env: Env) -> None:
    supervisor = env.auth(["supervisor"], ["WH-01.*"])
    made = await env.post(
        "/suppliers", {"code": "SUP", "name": "Sup", "qr_profile": {"parser": "gs1"}}, supervisor
    )
    assert made.status_code == 201
    operator = env.auth(["operator"], ["WH-01.*"])
    assert (await env.post("/suppliers", {"code": "X", "name": "X"}, operator)).status_code == 403
    assert (await env.patch(f"/suppliers/{made.json()['id']}", {"name": "Y"}, operator)).status_code == 403

    parsed = await env.post(f"/suppliers/{made.json()['id']}/parse", {"value": GS1_SCAN}, operator)
    assert parsed.status_code == 200, parsed.text
    assert parsed.json()["code"] == "(01)09506000134352(21)S1"
    assert parsed.json()["production_date"] == "2026-09-15"
    assert parsed.json()["quantity"] == "24"
    trial = {"qr_profile": {"parser": "opaque"}, "value": "x"}
    assert (await env.post("/suppliers/qr-profile/test", trial, operator)).status_code == 403


async def test_parse_failures_say_why(env: Env) -> None:
    acme = await supplier(env, "ACME", qr_profile={"parser": "gs1"})
    response = await env.post(f"/suppliers/{acme['id']}/parse", {"value": "(01)09506000134353"})
    assert response.status_code == 422
    problem = response.json()
    assert (problem["code"], problem["extras"]["reason"]) == ("QR_NOT_MATCHED", "check_digit")


async def test_patch_profile_with_optimistic_locking(env: Env) -> None:
    acme = await supplier(env, "ACME", notes="Ships Mondays")
    path = f"/suppliers/{acme['id']}"
    profile = {"parser": "url_template", "template": "https://acme.example/p/{code}?lot={lot}"}
    stale = await env.patch(path, {"qr_profile": profile}, **{"If-Match": '"7"'})
    assert stale.status_code == 412

    changed = await env.patch(
        path, {"qr_profile": profile, "notes": "", "phone": None}, **{"If-Match": '"1"'}
    )
    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert body["version"] == 2 and body["notes"] is None
    assert body["qr_profile"] == {**profile, "date_format": "YYMMDD"}
    same = await env.patch(path, {"qr_profile": profile})
    assert same.json()["version"] == 2, "an unchanged profile is not a change"

    parsed = await env.post(f"{path}/parse", {"value": "https://acme.example/p/A1?lot=L9"})
    assert parsed.json()["code"] == "A1" and parsed.json()["lot"] == "L9"
    assert (await env.patch(path, {"code": "NEW"})).status_code == 422
    assert (await env.patch(path, {"name": None})).json()["code"] == "NULL_NOT_ALLOWED"

    bad = await env.patch(path, {"qr_profile": {"parser": "regex", "pattern": "(?P<lot>x)"}})
    assert bad.status_code == 422


async def test_identify_the_supplier_from_a_scan(env: Env) -> None:
    acme = await supplier(env, "ACME", qr_profile={"parser": "gs1"})
    await supplier(env, "POLY", qr_profile={"parser": "gs1", "identity": "sscc"})
    blue_profile = {"parser": "url_template", "template": "https://blue.example/t/{code}?lot={lot}"}
    blue = await supplier(env, "BLUE", qr_profile=blue_profile)
    await supplier(env, "PLAIN")
    old = await supplier(env, "OLD", qr_profile={"parser": "gs1"})
    await env.patch(f"/suppliers/{old['id']}", {"status": "inactive"})
    operator = env.auth(["operator"], ["WH-01.*"])

    url = await env.post("/suppliers/identify", {"value": "https://blue.example/t/B-1?lot=L2"}, operator)
    assert url.status_code == 200, url.text
    assert [(m["id"], m["parsed"]["code"], m["parsed"]["lot"]) for m in url.json()["items"]] == [
        (blue["id"], "B-1", "L2")
    ]

    gs1 = (await env.post("/suppliers/identify", {"value": GS1_SCAN}, operator)).json()["items"]
    assert [m["code"] for m in gs1] == ["ACME"], "POLY needs an SSCC; OLD is inactive; PLAIN never matches"
    assert gs1[0]["id"] == acme["id"] and gs1[0]["parsed"]["quantity"] == "24"

    nothing = await env.post("/suppliers/identify", {"value": "just text"}, operator)
    assert nothing.json() == {"items": []}
    other = env.auth(["operator"], tenant_id=OTHER_TENANT)
    assert (await env.post("/suppliers/identify", {"value": GS1_SCAN}, other)).json() == {"items": []}


async def test_try_an_unsaved_profile(env: Env) -> None:
    trial = {
        "qr_profile": {"parser": "regex", "pattern": r"^(?P<code>\d+)-(?P<quantity>\d+)$"},
        "value": "778-12",
    }
    response = await env.post("/suppliers/qr-profile/test", trial)
    assert response.json()["code"] == "778" and response.json()["quantity"] == "12"
