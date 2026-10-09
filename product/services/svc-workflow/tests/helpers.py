"""Test client wrapper, a small catalog fed through the real catalog-event handlers, and a stand-in for
inventory: posting requests are read from the outbox and answered through the real inventory-event handlers."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import text
from wms_common.consumer import Envelope
from wms_common.db import Database
from wms_common.testing import TENANT, Keys

from wms_workflow import customer_orders, purchase_orders
from wms_workflow.inventory_events import inventory_handlers
from wms_workflow.replica import catalog_handlers

API = "/api/workflow/v1"
OCCURRED = "2026-10-06T10:00:00+00:00"

EA = "10000000-0000-4000-8000-000000000001"
KG = "10000000-0000-4000-8000-000000000002"
WH1 = "20000000-0000-4000-8000-000000000001"
WH1_A = "20000000-0000-4000-8000-000000000002"
WH2 = "20000000-0000-4000-8000-000000000003"
MAIN = "30000000-0000-4000-8000-000000000001"
ARCHIVE = "30000000-0000-4000-8000-000000000002"
PROD = "30000000-0000-4000-8000-000000000003"
BOLT = "40000000-0000-4000-8000-000000000001"  # lot_quantity, EA, needs QC
FLOUR = "40000000-0000-4000-8000-000000000002"  # expiry_group, KG (3 decimals)
NUT = "40000000-0000-4000-8000-000000000005"  # lot_quantity, no QC
ACME = "50000000-0000-4000-8000-000000000001"
OLDCO = "50000000-0000-4000-8000-000000000002"  # inactive supplier


def sku(sku_id: str, code: str, mode: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": sku_id,
        "sku_code": code,
        "name": code.title(),
        "tracking_mode": mode,
        "serialize_on": None,
        "base_uom_code": extra.pop("uom", "EA"),
        "requires_qc": extra.pop("requires_qc", True),
        "re_qc_on_transfer": extra.pop("re_qc_on_transfer", False),
        "status": "active",
        "version": 1,
    }


def envelope(event_type: str, payload: dict[str, Any], actor: str = "catalog") -> Envelope:
    return Envelope(
        event_id=uuid.uuid4(),
        event_type=event_type,
        occurred_at=OCCURRED,
        tenant_id=UUID(TENANT),
        actor=actor,
        schema_version=1,
        payload=payload,
    )


@dataclass
class Env:
    client: httpx.AsyncClient
    db: Database
    keys: Keys
    handlers: dict[str, Any] = field(
        default_factory=lambda: {
            **catalog_handlers(),
            **inventory_handlers(),
            **purchase_orders.commerce_handlers(),
            **customer_orders.commerce_handlers(),
        }
    )

    # --- auth ----------------------------------------------------------------------------------------

    def auth(self, roles: list[str], scopes: list[str] | None = None, sub: str = "user-1") -> dict[str, str]:
        token = self.keys.token(roles=roles, facility_scopes=scopes if scopes is not None else ["*"], sub=sub)
        return {"Authorization": f"Bearer {token}"}

    @property
    def operator(self) -> dict[str, str]:
        return self.auth(["operator"], sub="operator-1")

    @property
    def supervisor(self) -> dict[str, str]:
        return self.auth(["supervisor"], sub="supervisor-1")

    @property
    def inspector(self) -> dict[str, str]:
        return self.auth(["quality_inspector"], sub="inspector-1")

    @property
    def admin(self) -> dict[str, str]:
        return self.auth(["tenant_admin"], sub="admin-1")

    # --- events ------------------------------------------------------------------------------------------

    async def event(self, event_type: str, payload: dict[str, Any], actor: str = "catalog") -> None:
        async with self.db.session() as session:
            await self.handlers[event_type](session, envelope(event_type, payload, actor))

    async def seed_catalog(self) -> None:
        for uom_id, code, places in ((EA, "EA", 0), (KG, "KG", 3)):
            await self.event(
                "catalog.uom_created",
                {"id": uom_id, "code": code, "decimal_places": places, "status": "active", "version": 1},
            )
        for facility_id, code, path in (
            (WH1, "WH-01", "WH-01"),
            (WH1_A, "A", "WH-01.A"),
            (WH2, "WH-02", "WH-02"),
        ):
            await self.event(
                "catalog.facility_created",
                {
                    "id": facility_id,
                    "code": code,
                    "name": code,
                    "path": path,
                    "status": "active",
                    "version": 1,
                },
            )
        for store_id, code, kind, allocatable, default in (
            (MAIN, "MAIN", "storehouse", True, True),
            (ARCHIVE, "ARCHIVE", "archive", False, False),
            (PROD, "PROD", "production_store", True, False),
        ):
            await self.event(
                "catalog.store_created",
                {
                    "id": store_id,
                    "code": code,
                    "name": code,
                    "kind_code": kind,
                    "allocatable": allocatable,
                    "is_default": default,
                    "status": "active",
                    "version": 1,
                },
            )
        for record in (
            sku(BOLT, "BOLT", "lot_quantity", re_qc_on_transfer=True),
            sku(FLOUR, "FLOUR", "expiry_group", uom="KG"),
            sku(NUT, "NUT", "lot_quantity", requires_qc=False),
        ):
            await self.event("catalog.sku_created", record)
        for supplier_id, code, status in ((ACME, "ACME", "active"), (OLDCO, "OLDCO", "inactive")):
            await self.event(
                "catalog.supplier_created",
                {
                    "id": supplier_id,
                    "code": code,
                    "name": f"{code.title()} Ltd",
                    "qr_profile": {"parser": "opaque"},
                    "status": status,
                    "version": 1,
                },
            )

    async def outbox(self, event_type: str | None = None) -> list[dict[str, Any]]:
        rows = await self.rows("SELECT event_type, payload FROM workflow.outbox ORDER BY occurred_at, id")
        events = []
        for row in rows:
            body = json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"]
            if event_type is None or row["event_type"] == event_type:
                events.append({"type": row["event_type"], **body})
        return events

    async def last_request(self) -> dict[str, Any]:
        """The transaction of the latest posting request (what inventory would post)."""
        requests = await self.outbox("workflow.posting_requested")
        assert requests, "no posting request"
        return requests[-1]["payload"]["transaction"]  # type: ignore[no-any-return]

    async def answer(self, event_type: str, transaction: dict[str, Any], **out: Any) -> None:
        """Inventory posted ``transaction``: deliver its event (a TransactionOut payload)."""
        payload = {
            "id": str(uuid.uuid4()),
            "kind": transaction["kind"],
            "idempotency_key": transaction["idempotency_key"],
            "document_type": transaction["document_type"],
            "document_id": transaction["document_id"],
            "reason": None,
            "occurred_at": OCCURRED,
            "movements": [],
            "packs": [],
            "stock_items": [],
            "reservations": [],
            "transit": [],
            **out,
        }
        await self.event(event_type, payload, actor="user-from-request")

    async def reject(self, transaction: dict[str, Any], code: str, status: int = 409) -> None:
        await self.event(
            "inventory.posting_rejected",
            {
                "idempotency_key": transaction["idempotency_key"],
                "kind": transaction["kind"],
                "document_type": transaction["document_type"],
                "document_id": transaction["document_id"],
                "status": status,
                "code": code,
                "detail": "refused",
                "extras": {"sku_id": BOLT},
            },
            actor="user-from-request",
        )

    # --- API ---------------------------------------------------------------------------------------------

    async def get(self, path: str, headers: dict[str, str] | None = None, **params: Any) -> httpx.Response:
        params = {k: v for k, v in params.items() if v is not None}
        return await self.client.get(API + path, headers=headers or self.operator, params=params)

    async def post(
        self, path: str, body: dict[str, Any] | None = None, headers: dict[str, str] | None = None
    ) -> httpx.Response:
        return await self.client.post(API + path, json=body or {}, headers=headers or self.operator)

    async def scan(
        self, action: str, body: dict[str, Any], key: str | None = None, headers: dict[str, str] | None = None
    ) -> httpx.Response:
        sent = {**(headers or self.operator), "Idempotency-Key": key or f"scan-{uuid.uuid4()}"}
        return await self.client.post(f"{API}/scan/{action}", json=body, headers=sent)

    async def put(
        self, path: str, body: dict[str, Any], headers: dict[str, str] | None = None
    ) -> httpx.Response:
        return await self.client.put(API + path, json=body, headers=headers or self.operator)

    async def rows(self, statement: str, **params: Any) -> list[dict[str, Any]]:
        async with self.db.session() as session:
            return [dict(r) for r in (await session.execute(text(statement), params)).mappings()]


def ok(response: httpx.Response, status: int = 200) -> dict[str, Any]:
    assert response.status_code == status, response.text
    return response.json()  # type: ignore[no-any-return]


def movement(item: str, sku_id: str, quantity: str, to_status: str | None, from_status: str | None = None,
             facility: str = WH1, store: str = MAIN, code: str = "L-20261006-001") -> dict[str, Any]:  # fmt: skip
    return {
        "stock_item_id": item,
        "code": code,
        "item_kind": "lot",
        "sku_id": sku_id,
        "facility_id": facility,
        "store_id": store,
        "from_status": from_status,
        "to_status": to_status,
        "quantity": quantity,
        "ledger_kind": "receipt",
    }
