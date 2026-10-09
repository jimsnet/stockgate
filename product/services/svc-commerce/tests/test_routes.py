from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from wms_common.testing import TENANT, Keys, install_test_context, make_settings

from wms_commerce.main import create
from wms_commerce.settings import Settings


@pytest.fixture
def keys() -> Keys:
    return Keys()


@pytest.fixture
async def app(keys: Keys) -> AsyncIterator[FastAPI]:
    settings = make_settings(Settings, consumer_enabled=False)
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
    response = await client.get("/api/commerce/v1/info", headers={"Authorization": f"Bearer {keys.token()}"})
    assert response.status_code == 200
    assert response.json()["service"] == "commerce"
    assert response.json()["tenant_id"] == TENANT


async def test_info_requires_a_valid_token(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/commerce/v1/info")).status_code == 401


async def test_openapi_is_published(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/commerce/v1/openapi.json")
    assert response.status_code == 200
    assert "/api/commerce/v1/info" in response.json()["paths"]
