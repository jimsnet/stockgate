"""JWT validation against Keycloak (OIDC).

Rules (docs/design/07-auth-and-security.md):

* signature verified with keys from the JWKS endpoint (fetched over the internal network)
* ``iss`` must be one of the configured allowed issuers (it varies with the public host used)
* ``aud`` must contain the API audience, ``exp`` is required
* ``tenant_id`` claim is mandatory on every business token
* only asymmetric algorithms are accepted (never ``none`` / HMAC)
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import httpx
import jwt
from jwt import PyJWK

from .errors import Forbidden, ProblemError, Unauthenticated
from .scopes import FacilityScopes
from .settings import ServiceSettings

logger = logging.getLogger(__name__)

ALLOWED_ALGORITHMS = frozenset({"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384"})

SERVICE_ROLE = "service_worker"


@dataclass(frozen=True)
class Principal:
    user_id: str
    tenant_id: UUID
    roles: frozenset[str]
    scopes: FacilityScopes
    issuer: str
    username: str | None = None
    claims: Mapping[str, Any] = field(default_factory=dict, repr=False)

    @property
    def is_service(self) -> bool:
        return SERVICE_ROLE in self.roles

    def has_any_role(self, *roles: str) -> bool:
        return bool(self.roles.intersection(roles))

    def can_access_facility(self, facility_path: str) -> bool:
        return self.scopes.allows(facility_path)

    def require_facility(self, facility_path: str) -> None:
        if not self.can_access_facility(facility_path):
            raise Forbidden(
                "Facility is outside your access scope",
                code="FACILITY_OUT_OF_SCOPE",
                extras={"facility": facility_path},
            )


class JwksCache:
    """Caches signing keys; refreshes on TTL expiry or an unknown ``kid`` (rate limited)."""

    def __init__(
        self,
        url: str,
        http: httpx.AsyncClient,
        *,
        ttl_s: float = 600.0,
        min_refresh_s: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._url = url
        self._http = http
        self._ttl = ttl_s
        self._min_refresh = min_refresh_s
        self._clock = clock
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at: float | None = None
        self._lock = asyncio.Lock()

    async def key_for(self, kid: str | None) -> PyJWK:
        if not kid:
            raise Unauthenticated("Token has no key id", code="INVALID_TOKEN")
        now = self._clock()
        stale = self._fetched_at is None or now - self._fetched_at >= self._ttl
        if kid in self._keys and not stale:
            return self._keys[kid]
        async with self._lock:
            now = self._clock()
            stale = self._fetched_at is None or now - self._fetched_at >= self._ttl
            can_refresh = self._fetched_at is None or now - self._fetched_at >= self._min_refresh
            if (stale or kid not in self._keys) and can_refresh:
                await self._refresh()
            if kid in self._keys:
                return self._keys[kid]
        raise Unauthenticated("Unknown signing key", code="INVALID_TOKEN")

    async def _refresh(self) -> None:
        try:
            response = await self._http.get(self._url, timeout=5.0)
            response.raise_for_status()
            keys = {}
            for jwk in response.json().get("keys", []):
                if jwk.get("use", "sig") != "sig" or "kid" not in jwk:
                    continue
                try:
                    keys[jwk["kid"]] = PyJWK.from_dict(jwk)
                except Exception:  # noqa: BLE001 - skip unsupported key types, keep the rest
                    logger.warning("skipping unsupported JWK", extra={"kid": jwk.get("kid")})
            self._keys = keys
            self._fetched_at = self._clock()
        except (httpx.HTTPError, ValueError) as exc:
            if self._keys:
                # Identity provider hiccup: keep serving with the keys we already trust.
                logger.warning("JWKS refresh failed; using cached keys", extra={"error": str(exc)})
                self._fetched_at = self._clock() - self._ttl + self._min_refresh
                return
            raise ProblemError(
                "Identity provider is unavailable",
                status=503,
                code="IDENTITY_PROVIDER_UNAVAILABLE",
                title="Service unavailable",
            ) from exc


class TokenVerifier:
    def __init__(self, settings: ServiceSettings, jwks: JwksCache) -> None:
        if not settings.oidc_allowed_issuers:
            raise ValueError("OIDC_ALLOWED_ISSUERS must list at least one issuer")
        self._issuers = {i.rstrip("/") for i in settings.oidc_allowed_issuers}
        self._audience = settings.oidc_audience
        self._leeway = settings.oidc_leeway_s
        self._jwks = jwks

    async def verify(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise Unauthenticated("Malformed token", code="INVALID_TOKEN") from exc

        alg = header.get("alg")
        if alg not in ALLOWED_ALGORITHMS:
            raise Unauthenticated("Unsupported token algorithm", code="INVALID_TOKEN")

        jwk = await self._jwks.key_for(header.get("kid"))
        try:
            claims = jwt.decode(
                token,
                key=jwk.key,
                algorithms=[alg],
                audience=self._audience,
                leeway=self._leeway,
                options={"require": ["exp", "iss", "sub"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise Unauthenticated("Token expired", code="TOKEN_EXPIRED") from exc
        except jwt.PyJWTError as exc:
            raise Unauthenticated("Invalid token", code="INVALID_TOKEN") from exc

        issuer = str(claims["iss"]).rstrip("/")
        if issuer not in self._issuers:
            raise Unauthenticated("Untrusted token issuer", code="INVALID_TOKEN")

        return self._principal(claims, issuer)

    @staticmethod
    def _principal(claims: dict[str, Any], issuer: str) -> Principal:
        raw_tenant = claims.get("tenant_id")
        try:
            tenant_id = UUID(str(raw_tenant))
        except (ValueError, TypeError):
            raise Forbidden("Token carries no valid tenant", code="TENANT_CLAIM_MISSING") from None

        roles = claims.get("roles")
        if roles is None:
            roles = (claims.get("realm_access") or {}).get("roles", [])
        scopes = claims.get("facility_scopes", [])
        if isinstance(scopes, str):
            scopes = [scopes]

        return Principal(
            user_id=str(claims["sub"]),
            tenant_id=tenant_id,
            roles=frozenset(str(r) for r in roles),
            scopes=FacilityScopes(str(s) for s in scopes),
            issuer=issuer,
            username=claims.get("preferred_username"),
            claims=claims,
        )
