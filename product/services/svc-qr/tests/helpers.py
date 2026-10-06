"""Test client wrapper and events delivered through the real handlers (catalog, inventory, workflow)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import text
from wms_common.consumer import Envelope
from wms_common.db import Database
from wms_common.testing import TENANT, Keys

from wms_qr.projection import catalog_handlers, inventory_handlers, workflow_handlers

API = "/api/qr/v1"

WH1 = "20000000-0000-4000-8000-000000000001"
WH2 = "20000000-0000-4000-8000-000000000003"
MAIN = "30000000-0000-4000-8000-000000000001"
PROD = "30000000-0000-4000-8000-000000000003"
BOLT = "40000000-0000-4000-8000-000000000001"
FLOUR = "40000000-0000-4000-8000-000000000002"
PACK = "70000000-0000-4000-8000-000000000001"
G1 = "71000000-0000-4000-8000-000000000001"
G2 = "71000000-0000-4000-8000-000000000002"
LOT = "72000000-0000-4000-8000-000000000001"
ISSUE = "80000000-0000-4000-8000-000000000001"
TRANSFER = "80000000-0000-4000-8000-000000000002"


@dataclass
class Env:
    client: httpx.AsyncClient
    db: Database
    keys: Keys
    handlers: dict[str, Any] = field(
        default_factory=lambda: {**catalog_handlers(), **inventory_handlers(), **workflow_handlers()}
    )
    clock: int = 0

    def auth(self, roles: list[str], scopes: list[str] | None = None, sub: str = "user-1") -> dict[str, str]:
        token = self.keys.token(roles=roles, facility_scopes=scopes if scopes is not None else ["*"], sub=sub)
        return {"Authorization": f"Bearer {token}"}

    @property
    def operator(self) -> dict[str, str]:
        return self.auth(["operator"], sub="operator-1")

    async def event(self, event_type: str, payload: dict[str, Any]) -> None:
        self.clock += 1
        envelope = Envelope(
            event_id=uuid.uuid4(),
            event_type=event_type,
            occurred_at=f"2026-10-06T10:00:{self.clock:02d}+00:00",
            tenant_id=UUID(TENANT),
            actor="someone",
            schema_version=1,
            payload=payload,
        )
        async with self.db.session() as session:
            await self.handlers[event_type](session, envelope)

    async def seed_catalog(self) -> None:
        for facility_id, code, path in ((WH1, "WH-01", "WH-01"), (WH2, "WH-02", "WH-02")):
            await self.event(
                "catalog.facility_created",
                {
                    "id": facility_id,
                    "code": code,
                    "name": f"Site {code}",
                    "path": path,
                    "status": "active",
                    "version": 1,
                },
            )
        for store_id, code, kind in ((MAIN, "MAIN", "storehouse"), (PROD, "PROD", "production_store")):
            await self.event(
                "catalog.store_created",
                {
                    "id": store_id,
                    "code": code,
                    "name": f"Store {code}",
                    "kind_code": kind,
                    "status": "active",
                    "version": 1,
                },
            )
        for sku_id, code, mode, uom in (
            (BOLT, "BOLT", "lot_quantity", "EA"),
            (FLOUR, "FLOUR", "expiry_group", "KG"),
        ):
            await self.event(
                "catalog.sku_created",
                {
                    "id": sku_id,
                    "sku_code": code,
                    "name": code.title(),
                    "tracking_mode": mode,
                    "base_uom_code": uom,
                    "requires_qc": True,
                    "status": "active",
                    "version": 1,
                },
            )

    async def transaction(self, event_type: str, **parts: Any) -> None:
        payload = {
            "id": str(uuid.uuid4()),
            "kind": "x",
            "idempotency_key": str(uuid.uuid4()),
            "document_type": None,
            "document_id": None,
            "reason": None,
            "occurred_at": "2026-10-06T10:00:00+00:00",
            "movements": [],
            "packs": [],
            "stock_items": [],
            "reservations": [],
            "transit": [],
            **parts,
        }
        await self.event(event_type, payload)

    async def document(self, document_type: str, document_id: str, number: str, status: str) -> None:
        await self.event(
            "workflow.document_status_changed",
            {
                "document_type": document_type,
                "id": document_id,
                "number": number,
                "status": status,
                "previous_status": None,
            },
        )

    async def get(self, path: str, headers: dict[str, str] | None = None, **params: Any) -> httpx.Response:
        return await self.client.get(API + path, headers=headers or self.operator, params=params)

    async def post(
        self, path: str, body: dict[str, Any], headers: dict[str, str] | None = None
    ) -> httpx.Response:
        return await self.client.post(API + path, json=body, headers=headers or self.operator)

    async def rows(self, statement: str, **params: Any) -> list[dict[str, Any]]:
        async with self.db.session() as session:
            return [dict(r) for r in (await session.execute(text(statement), params)).mappings()]


def ok(response: httpx.Response, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()


def movement(
    item: str,
    code: str,
    kind: str,
    sku: str,
    quantity: str,
    to_status: str | None,
    from_status: str | None = None,
    facility: str = WH1,
    store: str = MAIN,
) -> dict[str, Any]:
    return {
        "stock_item_id": item,
        "code": code,
        "item_kind": kind,
        "sku_id": sku,
        "facility_id": facility,
        "store_id": store,
        "from_status": from_status,
        "to_status": to_status,
        "quantity": quantity,
        "ledger_kind": "x",
    }
