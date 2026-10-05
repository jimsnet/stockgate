from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest

from wms_common.auth import JwksCache, TokenVerifier
from wms_common.settings import ServiceSettings
from wms_common.testing import AUDIENCE, ISSUER, ISSUER_2, TENANT, FakeIdp, Keys

__all__ = ["AUDIENCE", "ISSUER", "ISSUER_2", "TENANT", "Clock", "FakeIdp", "Keys"]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def keys() -> Keys:
    return Keys()


@pytest.fixture
def idp(keys: Keys) -> FakeIdp:
    return FakeIdp(keys)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def settings() -> ServiceSettings:
    return ServiceSettings(service="demo", oidc_allowed_issuers=[ISSUER, ISSUER_2], oidc_audience=AUDIENCE)


@pytest.fixture
async def jwks(idp: FakeIdp, clock: Clock) -> AsyncIterator[JwksCache]:
    client = httpx.AsyncClient(transport=httpx.MockTransport(idp.handler))
    cache = JwksCache("http://idp/certs", client, ttl_s=600, min_refresh_s=30, clock=clock)
    yield cache
    await client.aclose()


@pytest.fixture
def verifier(settings: ServiceSettings, jwks: JwksCache) -> TokenVerifier:
    return TokenVerifier(settings, jwks)
