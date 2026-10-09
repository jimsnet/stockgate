"""Shared test client wrapper for the catalog API (fixtures live in conftest.py)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import text
from wms_common.consumer import Envelope
from wms_common.db import Database
from wms_common.testing import TENANT, Keys

from wms_catalog.stock_positions import inventory_handlers

API = "/api/catalog/v1"
OTHER_TENANT = "00000000-0000-4000-8000-000000000002"


@dataclass
class Env:
    client: httpx.AsyncClient
    db: Database
    keys: Keys

    def auth(self, roles: list[str], scopes: list[str] | None = None, **claims: Any) -> dict[str, str]:
        token = self.keys.token(
            roles=roles, facility_scopes=scopes if scopes is not None else ["*"], **claims
        )
        return {"Authorization": f"Bearer {token}"}

    @property
    def admin(self) -> dict[str, str]:
        return self.auth(["tenant_admin"])

    async def get(self, path: str, headers: dict[str, str] | None = None, **params: Any) -> httpx.Response:
        return await self.client.get(API + path, headers=headers or self.admin, params=params)

    async def post(
        self, path: str, body: dict[str, Any], headers: dict[str, str] | None = None
    ) -> httpx.Response:
        return await self.client.post(API + path, json=body, headers=headers or self.admin)

    async def patch(
        self, path: str, body: dict[str, Any], headers: dict[str, str] | None = None, **extra: str
    ) -> httpx.Response:
        return await self.client.patch(API + path, json=body, headers={**(headers or self.admin), **extra})

    async def scalar(self, statement: str, **params: Any) -> Any:
        async with self.db.session() as session:
            return (await session.execute(text(statement), params)).scalar_one()

    async def event(self, event_type: str, payload: dict[str, Any]) -> None:
        async with self.db.session() as session:
            await inventory_handlers()[event_type](
                session,
                Envelope(
                    event_id=uuid.uuid4(),
                    event_type=event_type,
                    occurred_at=payload.get("as_of", "2026-10-10T00:00:00+00:00"),
                    tenant_id=uuid.UUID(TENANT),
                    actor="inventory",
                    schema_version=1,
                    payload=payload,
                ),
            )

    async def rows(self, statement: str, **params: Any) -> list[dict[str, Any]]:
        async with self.db.session() as session:
            return [dict(r) for r in (await session.execute(text(statement), params)).mappings()]
