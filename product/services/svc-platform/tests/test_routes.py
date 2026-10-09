from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from wms_common.context import get_session
from wms_common.testing import TENANT, Keys, install_test_context, make_settings

from wms_platform.main import create
from wms_platform.settings import Settings


class FakeResult:
    def __init__(self, row: dict[str, Any] | None) -> None:
        self._row = row

    def mappings(self) -> FakeResult:
        return self

    def first(self) -> dict[str, Any] | None:
        return self._row


class FakeSession:
    """Stands in for AsyncSession; records the bound parameters so tenant scoping can be asserted."""

    def __init__(self, row: dict[str, Any] | None) -> None:
        self.row = row
        self.params: list[dict[str, Any]] = []

    async def execute(self, _statement: object, params: dict[str, Any]) -> FakeResult:
        self.params.append(params)
        return FakeResult(self.row)


TENANT_ROW: dict[str, Any] = {
    "id": UUID(TENANT),
    "code": "acme",
    "name": "Acme Corp",
    "status": "active",
    "default_locale": "en",
    "default_timezone": "UTC",
    "country": "IN",
    "base_currency": "INR",
    "created_at": datetime(2026, 10, 6, tzinfo=UTC),
    "qr_uri_scheme": "wms://",
}


@pytest.fixture
def keys() -> Keys:
    return Keys()


@pytest.fixture
def session() -> FakeSession:
    return FakeSession(TENANT_ROW)


@pytest.fixture
async def app(keys: Keys, session: FakeSession) -> AsyncIterator[FastAPI]:
    settings = make_settings(Settings)
    assert isinstance(settings, Settings)
    application = create(settings)
    http = install_test_context(application, settings, keys)

    async def fake_session() -> AsyncIterator[FakeSession]:
        yield session

    application.dependency_overrides[get_session] = fake_session
    yield application
    await http.aclose()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


def bearer(keys: Keys, **claims: Any) -> dict[str, str]:
    return {"Authorization": f"Bearer {keys.token(**claims)}"}


async def test_me_returns_identity_from_token(client: httpx.AsyncClient, keys: Keys) -> None:
    response = await client.get(
        "/api/platform/v1/me",
        headers=bearer(keys, roles=["viewer", "operator"], facility_scopes=["WH-01.*", "WH-02"]),
    )
    assert response.status_code == 200
    assert response.json() == {
        "user_id": "user-1",
        "username": "operator@example.com",
        "tenant_id": TENANT,
        "roles": ["operator", "viewer"],
        "facility_scopes": ["WH-01.*", "WH-02"],
    }


async def test_me_requires_a_token(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/platform/v1/me")
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")


async def test_my_tenant_is_scoped_by_the_token_tenant(
    client: httpx.AsyncClient, keys: Keys, session: FakeSession
) -> None:
    response = await client.get("/api/platform/v1/tenants/me", headers=bearer(keys))
    assert response.status_code == 200
    assert (response.json()["code"], response.json()["qr_uri_scheme"]) == ("acme", "wms://")
    assert session.params == [{"tenant_id": UUID(TENANT)}]


async def test_unprovisioned_tenant_is_a_clear_404(
    client: httpx.AsyncClient, keys: Keys, session: FakeSession
) -> None:
    session.row = None
    response = await client.get("/api/platform/v1/tenants/me", headers=bearer(keys))
    assert response.status_code == 404
    assert response.json()["code"] == "TENANT_NOT_PROVISIONED"


async def test_token_without_tenant_is_rejected(client: httpx.AsyncClient, keys: Keys) -> None:
    response = await client.get("/api/platform/v1/tenants/me", headers=bearer(keys, tenant_id=None))
    assert response.status_code == 403
    assert response.json()["code"] == "TENANT_CLAIM_MISSING"


async def test_openapi_is_published(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/platform/v1/openapi.json")
    assert response.status_code == 200
    assert "/api/platform/v1/me" in response.json()["paths"]
