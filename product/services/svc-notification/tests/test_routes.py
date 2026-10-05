from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from wms_common.testing import TENANT, Keys, install_test_context, make_settings

from wms_notification.main import create
from wms_notification.settings import Settings


@pytest.fixture
def keys() -> Keys:
    return Keys()


@pytest.fixture
async def app(keys: Keys) -> AsyncIterator[FastAPI]:
    settings = make_settings(Settings)
    assert isinstance(settings, Settings)
    application = create(settings)
    http = install_test_context(application, settings, keys)
    yield application
    await http.aclose()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_info_reports_service_and_tenant(client: httpx.AsyncClient, keys: Keys) -> None:
    response = await client.get(
        "/api/notification/v1/info", headers={"Authorization": f"Bearer {keys.token()}"}
    )
    assert response.status_code == 200
    assert response.json()["service"] == "notification"
    assert response.json()["tenant_id"] == TENANT


async def test_info_requires_a_valid_token(client: httpx.AsyncClient, keys: Keys) -> None:
    assert (await client.get("/api/notification/v1/info")).status_code == 401
    expired = keys.token(exp=1)
    response = await client.get("/api/notification/v1/info", headers={"Authorization": f"Bearer {expired}"})
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")


async def test_token_without_tenant_is_rejected(client: httpx.AsyncClient, keys: Keys) -> None:
    response = await client.get(
        "/api/notification/v1/info", headers={"Authorization": f"Bearer {keys.token(tenant_id=None)}"}
    )
    assert response.status_code == 403
    assert response.json()["code"] == "TENANT_CLAIM_MISSING"


async def test_openapi_is_published(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/notification/v1/openapi.json")
    assert response.status_code == 200
    assert "/api/notification/v1/info" in response.json()["paths"]
