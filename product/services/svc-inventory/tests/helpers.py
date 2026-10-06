"""Test client wrapper and a small catalog fed through the real catalog-event handlers."""

from __future__ import annotations

import itertools
import uuid
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import text
from wms_common.consumer import Envelope
from wms_common.db import Database
from wms_common.testing import TENANT, Keys

from wms_inventory.replica import catalog_handlers

API = "/api/inventory/v1"
OTHER_TENANT = "00000000-0000-4000-8000-000000000002"

# Fixed ids keep assertions readable.
EA = "10000000-0000-4000-8000-000000000001"
KG = "10000000-0000-4000-8000-000000000002"
WH1 = "20000000-0000-4000-8000-000000000001"
WH1_A = "20000000-0000-4000-8000-000000000002"
WH2 = "20000000-0000-4000-8000-000000000003"
MAIN = "30000000-0000-4000-8000-000000000001"
ARCHIVE = "30000000-0000-4000-8000-000000000002"
PROD = "30000000-0000-4000-8000-000000000003"
BOLT = "40000000-0000-4000-8000-000000000001"  # lot_quantity, EA, needs QC, shelf life 365
FLOUR = "40000000-0000-4000-8000-000000000002"  # expiry_group, KG (3 decimals), needs QC
SENSOR = "40000000-0000-4000-8000-000000000003"  # serialized at receipt, block 3
CABLE = "40000000-0000-4000-8000-000000000004"  # serialized on demand
NUT = "40000000-0000-4000-8000-000000000005"  # lot_quantity, no QC, no shelf life
ACME = (
    "50000000-0000-4000-8000-000000000001"  # suppliers are not copied; inventory records the id it is given
)
BOLTCO = "50000000-0000-4000-8000-000000000002"

_keys = itertools.count(1)


def key() -> str:
    return f"test-key-{next(_keys):06d}-{uuid.uuid4().hex[:8]}"


def sku(sku_id: str, code: str, mode: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": sku_id,
        "sku_code": code,
        "name": code.title(),
        "tracking_mode": mode,
        "serialize_on": extra.pop("serialize_on", "receive" if mode == "serialized_item" else None),
        "base_uom_code": extra.pop("uom", "EA"),
        "shelf_life_days": extra.pop("shelf_life_days", None),
        "default_block_size": extra.pop("default_block_size", None),
        "requires_qc": extra.pop("requires_qc", True),
        "re_qc_on_transfer": False,
        "status": extra.pop("status", "active"),
        "version": extra.pop("version", 1),
    }


@dataclass
class Env:
    client: httpx.AsyncClient
    db: Database
    keys: Keys
    handlers: dict[str, Any] = field(default_factory=catalog_handlers)

    # --- auth ----------------------------------------------------------------------------------------

    def auth(self, roles: list[str], scopes: list[str] | None = None, **claims: Any) -> dict[str, str]:
        token = self.keys.token(
            roles=roles, facility_scopes=scopes if scopes is not None else ["*"], **claims
        )
        return {"Authorization": f"Bearer {token}"}

    @property
    def service(self) -> dict[str, str]:
        return self.auth(["service_worker"], sub="svc-workflow")

    @property
    def supervisor(self) -> dict[str, str]:
        return self.auth(["supervisor"])

    @property
    def viewer(self) -> dict[str, str]:
        return self.auth(["viewer"])

    # --- catalog copy ----------------------------------------------------------------------------------

    async def event(self, event_type: str, payload: dict[str, Any], tenant: str = TENANT) -> None:
        envelope = Envelope(
            event_id=uuid.uuid4(),
            event_type=event_type,
            occurred_at="2026-10-06T00:00:00+00:00",
            tenant_id=UUID(tenant),
            actor="catalog",
            schema_version=1,
            payload=payload,
        )
        async with self.db.session() as session:
            await self.handlers[event_type](session, envelope)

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
                    "type": "warehouse",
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
            sku(BOLT, "BOLT", "lot_quantity", shelf_life_days=365),
            sku(FLOUR, "FLOUR", "expiry_group", uom="KG"),
            sku(SENSOR, "SENSOR", "serialized_item", default_block_size=3),
            sku(CABLE, "CABLE", "serialized_item", serialize_on="demand"),
            sku(NUT, "NUT", "lot_quantity", requires_qc=False),
        ):
            await self.event("catalog.sku_created", record)

    # --- API ---------------------------------------------------------------------------------------------

    async def get(self, path: str, headers: dict[str, str] | None = None, **params: Any) -> httpx.Response:
        params = {k: v for k, v in params.items() if v is not None}
        return await self.client.get(API + path, headers=headers or self.viewer, params=params)

    async def post(
        self, path: str, body: dict[str, Any], headers: dict[str, str] | None = None
    ) -> httpx.Response:
        return await self.client.post(API + path, json=body, headers=headers or self.service)

    async def tx(
        self, kind: str, lines: list[dict[str, Any]], headers: dict[str, str] | None = None, **extra: Any
    ) -> httpx.Response:
        if kind == "receipt":
            lines = [{"supplier_id": ACME, **line} for line in lines]
        body = {"idempotency_key": extra.pop("idempotency_key", key()), "kind": kind, "lines": lines, **extra}
        return await self.post("/transactions", body, headers)

    async def ok(self, kind: str, lines: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
        response = await self.tx(kind, lines, **extra)
        assert response.status_code == 201, response.text
        return response.json()  # type: ignore[no-any-return]

    async def receive(self, sku_id: str, quantity: str, facility: str = WH1, **line: Any) -> dict[str, Any]:
        return await self.ok(
            "receipt", [{"sku_id": sku_id, "facility_id": facility, "quantity": quantity, **line}]
        )

    async def balance(self, sku_id: str, facility: str = WH1, store: str = MAIN) -> dict[str, Any] | None:
        response = await self.get("/balances", sku_id=sku_id)
        assert response.status_code == 200, response.text
        for row in response.json()["items"]:
            if row["facility_id"] == facility and row["store_id"] == store:
                return row  # type: ignore[no-any-return]
        return None

    async def rows(self, statement: str, **params: Any) -> list[dict[str, Any]]:
        async with self.db.session() as session:
            return [dict(r) for r in (await session.execute(text(statement), params)).mappings()]
