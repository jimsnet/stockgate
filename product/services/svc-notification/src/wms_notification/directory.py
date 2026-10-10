"""Who may receive e-mail: the tenant's users as Keycloak knows them (read-only, ``view-users``).

The notification service signs in as its own client (``wms-notification``, secret in OpenBao at
``secret/wms/<env>/oidc/notification``) and reads, per tenant, every enabled user with an e-mail address,
their facility scopes, preferred language and effective realm roles (direct, through groups or composites).
A tenant's list is kept for ``ttl_s`` seconds, so a removed role or a disabled account stops mail within that
time.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import quote
from uuid import UUID

import httpx
from wms_common.openbao import OpenBaoClient
from wms_common.scopes import FacilityScopes

_PAGE = 100
_PARALLEL = 8


class DirectoryError(RuntimeError):
    pass


@dataclass(frozen=True)
class Person:
    user_id: str
    email: str
    name: str
    locale: str | None
    scopes: FacilityScopes
    roles: frozenset[str]

    def sees_any(self, facility_paths: Iterable[str]) -> bool:
        paths = list(facility_paths)
        return not paths or any(self.scopes.allows(p) for p in paths)


class Directory(Protocol):
    async def people(self, tenant_id: UUID) -> list[Person]: ...


@dataclass(frozen=True)
class KeycloakConfig:
    base_url: str
    realm: str
    client_id: str
    client_secret: str = field(repr=False)


async def load_keycloak_config(openbao: OpenBaoClient, env: str, base_url: str, realm: str) -> KeycloakConfig:
    data = await openbao.read(f"wms/{env}/oidc/notification")
    return KeycloakConfig(base_url.rstrip("/"), realm, data["client_id"], data["client_secret"])


def _first(attributes: dict[str, Any], name: str) -> str | None:
    values = attributes.get(name) or []
    return str(values[0]) if values else None


class KeycloakDirectory:
    def __init__(
        self, config: KeycloakConfig, *, ttl_s: float = 60.0, http: httpx.AsyncClient | None = None
    ) -> None:
        self._config = config
        self._ttl_s = ttl_s
        self._http = http or httpx.AsyncClient(timeout=10.0)
        self._token: tuple[str, float] | None = None
        self._cache: dict[UUID, tuple[float, list[Person]]] = {}

    async def aclose(self) -> None:
        await self._http.aclose()

    async def people(self, tenant_id: UUID) -> list[Person]:
        cached = self._cache.get(tenant_id)
        if cached and time.monotonic() - cached[0] < self._ttl_s:
            return cached[1]
        found = await self._load(tenant_id)
        self._cache[tenant_id] = (time.monotonic(), found)
        return found

    async def _load(self, tenant_id: UUID) -> list[Person]:
        users: list[dict[str, Any]] = []
        first = 0
        while True:
            page = await self._get(
                "users",
                {
                    "q": f"tenant_id:{tenant_id}",
                    "briefRepresentation": "false",
                    "first": str(first),
                    "max": str(_PAGE),
                },
            )
            users.extend(page)
            if len(page) < _PAGE:
                break
            first += _PAGE
        candidates = [
            u
            for u in users
            if u.get("enabled")
            and u.get("email")
            and _first(u.get("attributes") or {}, "tenant_id") == str(tenant_id)
        ]
        limit = asyncio.Semaphore(_PARALLEL)

        async def person(user: dict[str, Any]) -> Person:
            async with limit:
                mapped = await self._get(
                    f"users/{quote(user['id'], safe='')}/role-mappings/realm/composite", {}
                )
            attributes = user.get("attributes") or {}
            name = " ".join(p for p in (user.get("firstName"), user.get("lastName")) if p) or user["email"]
            return Person(
                user_id=user["id"],
                email=user["email"],
                name=name,
                locale=_first(attributes, "locale"),
                scopes=FacilityScopes(attributes.get("facility_scopes") or []),
                roles=frozenset(r["name"] for r in mapped),
            )

        return list(await asyncio.gather(*(person(u) for u in candidates)))

    async def _get(self, path: str, params: dict[str, str]) -> Any:
        url = f"{self._config.base_url}/admin/realms/{quote(self._config.realm, safe='')}/{path}"
        for attempt in (1, 2):
            response = await self._http.get(
                url, params=params, headers={"Authorization": f"Bearer {await self._access_token()}"}
            )
            if response.status_code == 401 and attempt == 1:
                self._token = None
                continue
            if response.status_code != 200:
                raise DirectoryError(f"user directory answered HTTP {response.status_code} for {path}")
            return response.json()
        raise DirectoryError("user directory refused the service's sign-in")

    async def _access_token(self) -> str:
        if self._token and time.monotonic() < self._token[1]:
            return self._token[0]
        cfg = self._config
        response = await self._http.post(
            f"{cfg.base_url}/realms/{quote(cfg.realm, safe='')}/protocol/openid-connect/token",
            data={"grant_type": "client_credentials"},
            auth=(cfg.client_id, cfg.client_secret),
        )
        if response.status_code != 200:
            raise DirectoryError(f"sign-in to the user directory failed (HTTP {response.status_code})")
        body = response.json()
        self._token = (body["access_token"], time.monotonic() + max(int(body.get("expires_in", 60)) - 30, 5))
        return self._token[0]


class StaticDirectory:
    """Fixed people per tenant, for tests."""

    def __init__(self, people: dict[UUID, list[Person]] | None = None) -> None:
        self.by_tenant = people or {}

    async def people(self, tenant_id: UUID) -> list[Person]:
        return list(self.by_tenant.get(tenant_id, []))
