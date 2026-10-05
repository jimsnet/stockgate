from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from wms_common.auth import JwksCache, TokenVerifier
from wms_common.settings import ServiceSettings

ISSUER = "http://localhost/auth/realms/wms"
ISSUER_2 = "https://stockgate.example.test/auth/realms/wms"
AUDIENCE = "wms-api"
TENANT = "00000000-0000-4000-8000-000000000001"
KID = "test-key-1"


class Keys:
    def __init__(self, kid: str = KID) -> None:
        self.kid = kid
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = json.loads(RSAAlgorithm.to_jwk(self.private.public_key()))
        jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
        self.jwk = jwk

    def token(self, **overrides: Any) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": "user-1",
            "preferred_username": "operator@example.com",
            "iat": now,
            "exp": now + 300,
            "tenant_id": TENANT,
            "roles": ["operator"],
            "facility_scopes": ["WH-01.*"],
        }
        claims.update(overrides)
        # Passing None removes a claim entirely (to test "claim missing").
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(claims, self.private, algorithm="RS256", headers={"kid": self.kid})


class FakeIdp:
    """Serves a JWKS document and counts fetches; can be switched off to simulate an outage."""

    def __init__(self, keys: Keys) -> None:
        self.keys = [keys]
        self.fetches = 0
        self.down = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.fetches += 1
        if self.down:
            return httpx.Response(503)
        return httpx.Response(200, json={"keys": [k.jwk for k in self.keys]})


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
