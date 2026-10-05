"""Seed, bootstrap and branding against a real PostgreSQL (migrations applied by the fixtures)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from wms_common.db import Database
from wms_common.testing import TENANT, Keys, install_test_context, make_settings

from wms_platform.main import create
from wms_platform.seed import apply_seed
from wms_platform.settings import SeedSettings, Settings

OTHER_TENANT = "00000000-0000-4000-8000-000000000002"


def seed_settings(**overrides: Any) -> SeedSettings:
    values: dict[str, Any] = {
        "default_tenant_id": TENANT,
        "default_tenant_slug": "acme",
        "seed_company_name": "Acme Corp",
        "seed_product_name": "Widget Hub",
        "seed_qr_uri_scheme": "wms://",
        "seed_hosts": "localhost, Widgets.Example.com",
    }
    values.update(overrides)
    return SeedSettings(**values)


@dataclass
class Env:
    client: httpx.AsyncClient
    db: Database
    keys: Keys

    async def seed(self, **overrides: Any) -> dict[str, int]:
        async with self.db.session() as session:
            return await apply_seed(session, seed_settings(**overrides))

    async def sql(self, statement: str, **params: Any) -> None:
        async with self.db.session() as session:
            await session.execute(text(statement), params)

    def admin(self, **claims: Any) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.keys.token(roles=['tenant_admin'], **claims)}"}


@pytest.fixture
async def env(clean_db: str) -> AsyncIterator[Env]:
    keys = Keys()
    db = Database(clean_db)
    settings = make_settings(Settings)
    assert isinstance(settings, Settings)
    app = create(settings)
    http = install_test_context(app, settings, keys, db=db)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        yield Env(client, db, keys)
    await db.dispose()
    await http.aclose()


BOOTSTRAP = "/api/platform/v1/bootstrap"


# --- seed ----------------------------------------------------------------------------------------


async def test_seed_creates_tenant_branding_and_hosts_once(env: Env) -> None:
    assert await env.seed() == {"tenant": 1, "branding": 1, "hosts": 2}
    assert await env.seed() == {"tenant": 0, "branding": 0, "hosts": 0}


async def test_seed_never_overwrites_admin_edits(env: Env) -> None:
    await env.seed()
    await env.sql("UPDATE platform.tenant_branding SET product_name = 'Edited by admin'")
    await env.seed(seed_product_name="Something Else")
    response = await env.client.get(BOOTSTRAP, headers={"X-Forwarded-Host": "localhost"})
    assert response.json()["branding"]["product_name"] == "Edited by admin"


async def test_seed_rejects_bad_input(env: Env) -> None:
    with pytest.raises(ValueError, match="SEED_DEFAULT_LOCALE"):
        await env.seed(seed_default_locale="xx")
    with pytest.raises(ValueError, match="SEED_HOSTS"):
        await env.seed(seed_hosts="ok.example.com,bad host!")


def test_seed_settings_have_no_brand_defaults() -> None:
    with pytest.raises(ValueError, match="seed_company_name"):
        SeedSettings(default_tenant_id=TENANT, default_tenant_slug="acme")


# --- bootstrap -----------------------------------------------------------------------------------


async def test_bootstrap_returns_branding_theme_and_locales(env: Env) -> None:
    await env.seed()
    response = await env.client.get(BOOTSTRAP, headers={"X-Forwarded-Host": "localhost"})
    assert response.status_code == 200
    body = response.json()
    assert body["tenant_code"] == "acme"
    assert body["default_locale"] == "en"
    assert body["branding"]["product_name"] == "Widget Hub"
    assert body["branding"]["company_name"] == "Acme Corp"
    assert body["branding"]["logo_url"] is None
    assert body["branding"]["theme"]["color"]["primaryForeground"] == "#ffffff"
    assert {(loc["code"], loc["dir"]) for loc in body["locales"]} == {
        ("en", "ltr"),
        ("hi", "ltr"),
        ("ar", "rtl"),
    }
    assert "qr_uri_scheme" not in body["branding"]  # not public


async def test_bootstrap_host_matching_ignores_case_and_port(env: Env) -> None:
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

    for host, expected in [
        ("WIDGETS.example.COM:8443", "Widget Hub"),
        ("localhost:3000", "Widget Hub"),
        ("other.example.com", "Other Product"),
    ]:
        response = await env.client.get(BOOTSTRAP, headers={"X-Forwarded-Host": host})
        assert response.json()["branding"]["product_name"] == expected, host

    # Two tenants and an unmapped host: refuse rather than guess. Only the first forwarded host counts.
    for host in ("unknown.example.com", "evil.com, other.example.com"):
        response = await env.client.get(BOOTSTRAP, headers={"X-Forwarded-Host": host})
        assert response.status_code == 404, host
        assert response.json()["code"] == "TENANT_NOT_FOUND"


async def test_unmapped_host_gets_the_only_tenant(env: Env) -> None:
    await env.seed()
    response = await env.client.get(BOOTSTRAP, headers={"X-Forwarded-Host": "192.168.1.20:8080"})
    assert response.status_code == 200
    assert response.json()["branding"]["product_name"] == "Widget Hub"


async def test_tenant_query_parameter(env: Env) -> None:
    await env.seed()
    assert (await env.client.get(BOOTSTRAP, params={"tenant": "acme"})).status_code == 200
    assert (await env.client.get(BOOTSTRAP, params={"tenant": "nope"})).status_code == 404
    bad = await env.client.get(BOOTSTRAP, params={"tenant": "x; DROP TABLE"})
    assert bad.status_code == 422


async def test_suspended_tenant_is_not_served(env: Env) -> None:
    await env.seed()
    await env.sql("UPDATE platform.tenants SET status = 'suspended'")
    response = await env.client.get(BOOTSTRAP, headers={"X-Forwarded-Host": "localhost"})
    assert response.status_code == 404


async def test_bootstrap_is_cacheable_and_supports_etag(env: Env) -> None:
    await env.seed()
    headers = {"X-Forwarded-Host": "localhost"}
    first = await env.client.get(BOOTSTRAP, headers=headers)
    assert first.headers["cache-control"] == "public, max-age=60"
    assert "x-forwarded-host" in first.headers["vary"].lower()
    second = await env.client.get(BOOTSTRAP, headers={**headers, "If-None-Match": first.headers["etag"]})
    assert second.status_code == 304
    assert second.content == b""

    await env.sql("UPDATE platform.tenant_branding SET product_name = 'Renamed', updated_at = now()")
    third = await env.client.get(BOOTSTRAP, headers={**headers, "If-None-Match": first.headers["etag"]})
    assert third.status_code == 200
    assert third.headers["etag"] != first.headers["etag"]


async def test_invalid_stored_theme_falls_back_to_default(env: Env) -> None:
    await env.seed()
    await env.sql('UPDATE platform.tenant_branding SET theme_json = \'{"color": {"primary": "url(x)"}}\'')
    response = await env.client.get(BOOTSTRAP, headers={"X-Forwarded-Host": "localhost"})
    assert response.status_code == 200
    assert response.json()["branding"]["theme"]["color"]["primary"] == "#0b6e4f"


async def test_logo_url_appears_only_when_an_asset_exists(env: Env) -> None:
    await env.seed()
    await env.sql("UPDATE platform.tenant_branding SET logo_object_key = 'branding/logo.png'")
    body = (await env.client.get(BOOTSTRAP, headers={"X-Forwarded-Host": "localhost"})).json()
    assert body["branding"]["logo_url"] == "/api/platform/v1/assets/logo"
    assert "branding/logo.png" not in str(body)  # internal object keys never leak


# --- admin branding ------------------------------------------------------------------------------


async def test_branding_requires_an_admin_role(env: Env) -> None:
    await env.seed()
    url = "/api/platform/v1/branding"
    assert (await env.client.get(url)).status_code == 401
    viewer = {"Authorization": f"Bearer {env.keys.token(roles=['viewer', 'supervisor'])}"}
    assert (await env.client.get(url, headers=viewer)).status_code == 403
    ok = await env.client.get(url, headers=env.admin())
    assert ok.status_code == 200
    assert ok.json()["qr_uri_scheme"] == "wms://"
    assert ok.json()["tenant_code"] == "acme"


async def test_branding_is_scoped_to_the_token_tenant(env: Env) -> None:
    await env.seed()
    response = await env.client.get("/api/platform/v1/branding", headers=env.admin(tenant_id=OTHER_TENANT))
    assert response.status_code == 404


# --- database rules the application relies on ----------------------------------------------------


async def test_tenant_code_is_case_insensitively_unique(env: Env) -> None:
    await env.seed()
    with pytest.raises(IntegrityError):
        await env.sql(
            "INSERT INTO platform.tenants (id, code, name) VALUES (:id, 'ACME', 'Dup')", id=OTHER_TENANT
        )


async def test_feature_flag_scope_key_is_unique_even_for_the_global_scope(env: Env) -> None:
    await env.sql(
        "INSERT INTO platform.feature_flags (id, tenant_id, key, enabled) "
        "VALUES (gen_random_uuid(), NULL, 'qc_gate', true)"
    )
    with pytest.raises(IntegrityError):
        await env.sql(
            "INSERT INTO platform.feature_flags (id, tenant_id, key, enabled) "
            "VALUES (gen_random_uuid(), NULL, 'qc_gate', false)"
        )
