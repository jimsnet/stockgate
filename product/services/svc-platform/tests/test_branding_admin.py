"""Branding edits, logo/favicon uploads and the public asset route against a real PostgreSQL."""

from __future__ import annotations

import io
from typing import Any

import httpx
from PIL import Image
from wms_common.testing import TENANT, Keys, install_test_context, make_settings

from wms_platform.main import create
from wms_platform.settings import Settings

from .conftest import BUCKET, OTHER_TENANT, Env

BRANDING = "/api/platform/v1/branding"
BOOTSTRAP = "/api/platform/v1/bootstrap"
LOCAL = {"X-Forwarded-Host": "localhost"}


def png(width: int = 400, height: int = 100, color: tuple[int, int, int] = (200, 30, 30)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), color).save(out, format="PNG")
    return out.getvalue()


def upload_headers(env: Env, content_type: str = "image/png", **extra: str) -> dict[str, str]:
    return {**env.admin(), "Content-Type": content_type, **extra}


async def events(env: Env) -> list[dict[str, Any]]:
    return await env.rows("SELECT topic, event_type, payload FROM platform.outbox ORDER BY occurred_at")


# --- PATCH ---------------------------------------------------------------------------------------


async def test_patch_updates_fields_bumps_version_and_emits_event(env: Env) -> None:
    await env.seed()
    before = await env.client.get(BRANDING, headers=env.admin())
    assert before.headers["etag"] == '"1"'

    response = await env.client.patch(
        BRANDING,
        headers={**env.admin(), "If-Match": '"1"'},
        json={
            "product_name": "  Depot One ",
            "support_url": "https://help.example.com/wms",
            "default_locale": "ar",
            "default_timezone": "Asia/Dubai",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["product_name"] == "Depot One"
    assert body["company_name"] == "Acme Corp"
    assert body["default_locale"] == "ar"
    assert body["default_timezone"] == "Asia/Dubai"
    assert body["version"] == 2
    assert response.headers["etag"] == '"2"'

    public = (await env.client.get(BOOTSTRAP, headers=LOCAL)).json()
    assert public["branding"]["product_name"] == "Depot One"
    assert public["default_locale"] == "ar"
    assert public["default_timezone"] == "Asia/Dubai"

    [event] = await events(env)
    assert event["topic"] == "wms.platform.events"
    assert event["event_type"] == "platform.branding_updated"
    assert event["payload"]["actor"] == "user-1"
    assert event["payload"]["payload"] == {
        "tenant_code": "acme",
        "version": 2,
        "changed": ["default_locale", "default_timezone", "product_name", "support_url"],
        "profile": {
            "company_name": "Acme Corp",
            "country": "IN",
            "base_currency": "INR",
            "default_timezone": "Asia/Dubai",
        },
    }


async def test_country_and_base_currency_are_tenant_fields(env: Env) -> None:
    await env.seed()
    response = await env.client.patch(
        BRANDING, json={"country": "ae", "base_currency": "aed"}, headers=env.admin()
    )
    assert response.status_code == 200, response.text
    assert (response.json()["country"], response.json()["base_currency"]) == ("AE", "AED")
    [event] = await events(env)
    assert event["payload"]["payload"]["profile"]["country"] == "AE"
    bad = await env.client.patch(BRANDING, json={"country": "India"}, headers=env.admin())
    assert bad.status_code == 422
    [row] = await env.rows("SELECT updated_by FROM platform.tenant_branding")
    assert row["updated_by"] == "user-1"


async def test_the_theme_is_not_edited_through_branding(env: Env) -> None:
    await env.seed()
    branding = (await env.client.get(BRANDING, headers=env.admin())).json()
    assert branding["default_theme_id"] == "light"
    response = await env.client.patch(BRANDING, headers=env.admin(), json={"theme": branding["theme"]})
    assert response.status_code == 422  # the theme library (/themes) owns it


async def test_patch_rejects_bad_values(env: Env) -> None:
    await env.seed()
    cases: list[dict[str, Any]] = [
        {"product_name": ""},
        {"product_name": None},
        {"theme": None},
        {"support_url": "javascript:alert(1)"},
        {"support_url": "ftp://files.example.com"},
        {"default_locale": "fr"},
        {"default_timezone": "Mars/Olympus"},
        {"qr_uri_scheme": "other://"},  # fixed at provisioning
        {"logo_url": "/x.png"},
    ]
    for case in cases:
        response = await env.client.patch(BRANDING, headers=env.admin(), json=case)
        assert response.status_code == 422, case
    assert (await env.rows("SELECT version FROM platform.tenant_branding"))[0]["version"] == 1
    assert await events(env) == []


async def test_support_url_can_be_cleared(env: Env) -> None:
    await env.seed(seed_support_url="https://help.example.com")
    response = await env.client.patch(BRANDING, headers=env.admin(), json={"support_url": None})
    assert response.status_code == 200
    assert response.json()["support_url"] is None


async def test_patch_with_a_stale_version_is_refused(env: Env) -> None:
    await env.seed()
    await env.client.patch(BRANDING, headers=env.admin(), json={"company_name": "First"})
    stale = await env.client.patch(
        BRANDING, headers={**env.admin(), "If-Match": '"1"'}, json={"company_name": "Second"}
    )
    assert stale.status_code == 412
    assert stale.json()["code"] == "VERSION_MISMATCH"
    assert stale.json()["extras"]["current_version"] == 2


async def test_empty_patch_changes_nothing(env: Env) -> None:
    await env.seed()
    response = await env.client.patch(BRANDING, headers=env.admin(), json={})
    assert response.status_code == 200
    assert response.json()["version"] == 1
    assert await events(env) == []


async def test_writes_need_an_admin_of_this_tenant(env: Env) -> None:
    await env.seed()
    supervisor = {"Authorization": f"Bearer {env.keys.token(roles=['supervisor'])}"}
    assert (await env.client.patch(BRANDING, json={"company_name": "X"})).status_code == 401
    assert (
        await env.client.patch(BRANDING, headers=supervisor, json={"company_name": "X"})
    ).status_code == 403
    upload = await env.client.put(
        f"{BRANDING}/assets/logo", headers={**supervisor, "Content-Type": "image/png"}, content=png()
    )
    assert upload.status_code == 403
    other = await env.client.patch(
        BRANDING, headers=env.admin(tenant_id=OTHER_TENANT), json={"company_name": "X"}
    )
    assert other.status_code == 404
    assert env.store.objects == {}


# --- logo and favicon ----------------------------------------------------------------------------


async def test_logo_upload_is_stored_served_and_replaced(env: Env) -> None:
    await env.seed()
    first = await env.client.put(f"{BRANDING}/assets/logo", headers=upload_headers(env), content=png())
    assert first.status_code == 200, first.text
    logo_url = first.json()["logo_url"]
    assert logo_url.startswith("/api/platform/v1/assets/logo-") and logo_url.endswith(".png")
    assert first.json()["version"] == 2
    [(bucket, key)] = env.store.objects
    assert bucket == BUCKET
    assert key.startswith(f"tenants/{TENANT}/logo-")

    public = (await env.client.get(BOOTSTRAP, headers=LOCAL)).json()
    assert public["branding"]["logo_url"] == logo_url
    served = await env.client.get(logo_url, headers=LOCAL)
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/png"
    assert "immutable" in served.headers["cache-control"]
    assert "sandbox" in served.headers["content-security-policy"]
    assert Image.open(io.BytesIO(served.content)).size == (400, 100)

    second = await env.client.put(
        f"{BRANDING}/assets/logo", headers=upload_headers(env), content=png(color=(0, 0, 255))
    )
    new_url = second.json()["logo_url"]
    assert new_url != logo_url
    [(_, new_key)] = env.store.objects  # the replaced file is deleted after the commit
    assert new_key != key
    assert (await env.client.get(logo_url, headers=LOCAL)).status_code == 404

    [upload_event, replace_event] = await events(env)
    assert upload_event["payload"]["payload"]["changed"] == ["logo"]
    assert replace_event["payload"]["payload"]["version"] == 3


async def test_uploading_the_same_image_again_is_a_no_op(env: Env) -> None:
    await env.seed()
    image = png()
    first = await env.client.put(f"{BRANDING}/assets/logo", headers=upload_headers(env), content=image)
    again = await env.client.put(f"{BRANDING}/assets/logo", headers=upload_headers(env), content=image)
    assert again.json()["logo_url"] == first.json()["logo_url"]
    assert again.json()["version"] == 2
    assert len(env.store.objects) == 1


async def test_favicon_is_squared(env: Env) -> None:
    await env.seed()
    response = await env.client.put(
        f"{BRANDING}/assets/favicon", headers=upload_headers(env), content=png(64, 32)
    )
    assert response.status_code == 200
    served = await env.client.get(response.json()["favicon_url"], headers=LOCAL)
    assert Image.open(io.BytesIO(served.content)).size == (64, 64)
    assert response.json()["logo_url"] is None


async def test_asset_can_be_removed(env: Env) -> None:
    await env.seed()
    url = (
        await env.client.put(f"{BRANDING}/assets/logo", headers=upload_headers(env), content=png())
    ).json()["logo_url"]
    response = await env.client.delete(f"{BRANDING}/assets/logo", headers=env.admin())
    assert response.status_code == 200
    assert response.json()["logo_url"] is None
    assert env.store.objects == {}
    assert (await env.client.get(url, headers=LOCAL)).status_code == 404
    again = await env.client.delete(f"{BRANDING}/assets/logo", headers=env.admin())
    assert again.json()["version"] == response.json()["version"]


async def test_bad_uploads_are_refused_without_storing_anything(env: Env) -> None:
    await env.seed()
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    cases = [
        ("image/svg+xml", svg, 415, "UNSUPPORTED_IMAGE_TYPE"),
        ("application/octet-stream", png(), 415, "UNSUPPORTED_IMAGE_TYPE"),
        ("image/png", b"not an image at all", 415, "UNSUPPORTED_IMAGE_TYPE"),
        ("image/png", b"", 422, "INVALID_IMAGE"),
        ("image/png", png(8, 8), 422, "IMAGE_DIMENSIONS"),
        ("image/png", b"\0" * (2 * 1024 * 1024 + 1), 413, "IMAGE_TOO_LARGE"),
    ]
    for content_type, data, status, code in cases:
        response = await env.client.put(
            f"{BRANDING}/assets/logo", headers=upload_headers(env, content_type), content=data
        )
        assert response.status_code == status, code
        assert response.json()["code"] == code
    unknown_kind = await env.client.put(
        f"{BRANDING}/assets/banner", headers=upload_headers(env), content=png()
    )
    assert unknown_kind.status_code == 422
    assert env.store.objects == {}
    assert await events(env) == []


async def test_asset_route_serves_only_the_current_file_of_the_hosts_tenant(env: Env) -> None:
    await env.seed()
    await env.sql(
        "INSERT INTO platform.tenants (id, code, name) VALUES (:id, 'other', 'Other Co')", id=OTHER_TENANT
    )
    await env.sql(
        "INSERT INTO platform.tenant_branding (tenant_id, product_name, company_name, qr_uri_scheme) "
        "VALUES (:id, 'Other Product', 'Other Co', 'wms://')",
        id=OTHER_TENANT,
    )
    await env.sql(
        "INSERT INTO platform.tenant_hosts (host, tenant_id) VALUES ('other.example.com', :id)",
        id=OTHER_TENANT,
    )
    url = (
        await env.client.put(f"{BRANDING}/assets/logo", headers=upload_headers(env), content=png())
    ).json()["logo_url"]
    assert (await env.client.get(url, headers=LOCAL)).status_code == 200
    assert (await env.client.get(url, headers={"X-Forwarded-Host": "other.example.com"})).status_code == 404
    favicon_name = url.replace("/logo-", "/favicon-")
    assert (await env.client.get(favicon_name, headers=LOCAL)).status_code == 404
    for bad in ("../secrets.png", "logo-ABC.png", "logo.svg"):
        assert (await env.client.get(f"/api/platform/v1/assets/{bad}", headers=LOCAL)).status_code in (
            404,
            422,
        )


async def test_uploads_answer_503_without_an_object_store(env: Env) -> None:
    await env.seed()
    settings = make_settings(Settings)
    assert isinstance(settings, Settings)
    app = create(settings)
    keys = Keys()
    http = install_test_context(app, settings, keys, db=env.db)
    admin = {"Authorization": f"Bearer {keys.token(roles=['tenant_admin'])}"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.put(
            f"{BRANDING}/assets/logo", headers={**admin, "Content-Type": "image/png"}, content=png()
        )
        assert response.status_code == 503
        assert response.json()["code"] == "OBJECT_STORE_UNAVAILABLE"
        still_fine = await client.patch(BRANDING, headers=admin, json={"company_name": "Still fine"})
        assert still_fine.status_code == 200
    await http.aclose()
