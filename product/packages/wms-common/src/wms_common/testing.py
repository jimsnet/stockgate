"""Test helpers shared by the library's own tests and every service's tests.

Nothing here is imported by production code paths. It lets a service test run its real FastAPI app with
real JWT verification against an in-memory key set, without Keycloak, OpenBao or Postgres.
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from jwt.algorithms import RSAAlgorithm

from .auth import JwksCache, TokenVerifier
from .context import AppContext
from .db import Database
from .health import HealthRegistry
from .settings import ServiceSettings

ISSUER = "http://localhost/auth/realms/wms"
ISSUER_2 = "https://stockgate.example.test/auth/realms/wms"
AUDIENCE = "wms-api"
TENANT = "00000000-0000-4000-8000-000000000001"
KID = "test-key-1"


class Keys:
    """An RSA signing key plus the matching JWKS entry."""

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


def make_settings(settings_cls: type[ServiceSettings], **overrides: Any) -> ServiceSettings:
    """Settings for tests: both issuers allowed, no OpenBao, no telemetry."""
    values: dict[str, Any] = {
        "oidc_allowed_issuers": [ISSUER, ISSUER_2],
        "oidc_audience": AUDIENCE,
        "telemetry_enabled": False,
    }
    values.update(overrides)
    return settings_cls(**values)


def install_test_context(
    app: FastAPI,
    settings: ServiceSettings,
    keys: Keys,
    *,
    db: Database | None = None,
) -> httpx.AsyncClient:
    """Attach the context the lifespan would build. Returns the JWKS client (caller may close it).

    ``httpx.ASGITransport`` does not run lifespan events, so tests call this instead.
    """
    http = httpx.AsyncClient(transport=httpx.MockTransport(FakeIdp(keys).handler))
    verifier = TokenVerifier(settings, JwksCache("http://idp/certs", http))
    app.state.ctx = AppContext(settings=settings, verifier=verifier, health=HealthRegistry(), db=db)
    return http
