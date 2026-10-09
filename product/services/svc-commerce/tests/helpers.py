"""Test client wrapper and a small catalog fed through the real catalog-event handlers.

Two facilities in different Indian states (Maharashtra 27, Karnataka 29) so both intra-state (CGST+SGST)
and inter-state (IGST) supplies can be exercised.
"""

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

from wms_commerce import customer_orders, purchase_orders
from wms_commerce.einvoice_portal import Credentials, PortalError, Registration
from wms_commerce.replica import catalog_handlers, platform_handlers

API = "/api/commerce/v1"
OCCURRED = "2026-10-09T10:00:00+00:00"

EA = "10000000-0000-4000-8000-000000000001"
KG = "10000000-0000-4000-8000-000000000002"
WH1 = "20000000-0000-4000-8000-000000000001"  # Maharashtra (27)
WH2 = "20000000-0000-4000-8000-000000000003"  # Karnataka (29)
BOLT = "40000000-0000-4000-8000-000000000001"  # raw material, GST 18 %, EA
FLOUR = "40000000-0000-4000-8000-000000000002"  # raw material, GST 5 %, KG (3 decimals)
WIDGET = "40000000-0000-4000-8000-000000000003"  # finished good, GST 18 %, EA
ACME = "50000000-0000-4000-8000-000000000001"  # supplier in Maharashtra
FARCO = "50000000-0000-4000-8000-000000000002"  # supplier in Karnataka
OLDCO = "50000000-0000-4000-8000-000000000003"  # inactive supplier
HOMECO = "60000000-0000-4000-8000-000000000001"  # customer in Maharashtra
AWAYCO = "60000000-0000-4000-8000-000000000002"  # customer in Karnataka, credit limit 10,000

GSTIN_WH1 = "27AAPFU0939F1ZV"
GSTIN_WH2 = "29AAPFU0939F1Z1"


def address(region: str, city: str = "City") -> dict[str, Any]:
    return {
        "line1": "1 Main Road",
        "line2": None,
        "city": city,
        "region": region,
        "postal_code": "400001",
        "country": "IN",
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


class FakeSecrets:
    def __init__(self) -> None:
        self.data: dict[str, str] | None = None

    async def read(self, tenant_id: UUID) -> dict[str, str] | None:
        return self.data


@dataclass
class FakePortal:
    """Stands in for the IRP. ``fail`` makes the next call raise it."""

    invoices: list[dict[str, Any]] = field(default_factory=list)
    eways: list[dict[str, Any]] = field(default_factory=list)
    pings: int = 0
    fail: PortalError | None = None
    used: list[Registration] = field(default_factory=list)

    def factory(self, registration: Registration, credentials: Credentials, timeout_s: float) -> FakePortal:
        self.used.append(registration)
        return self

    def _maybe_fail(self) -> None:
        if self.fail is not None:
            error, self.fail = self.fail, None
            raise error

    async def aclose(self) -> None:
        return None

    async def ping(self) -> None:
        self._maybe_fail()
        self.pings += 1

    async def register_invoice(self, document: dict[str, Any]) -> dict[str, Any]:
        self._maybe_fail()
        self.invoices.append(document)
        n = len(self.invoices)
        return {
            "Irn": f"{n:064x}",
            "AckNo": 112610000000000 + n,
            "AckDt": "2026-10-09 18:30:00",
            "SignedQRCode": f"signed-qr-{n}",
        }

    async def eway_by_irn(self, request: dict[str, Any]) -> dict[str, Any]:
        self._maybe_fail()
        self.eways.append(request)
        return {
            "EwbNo": 331000000000 + len(self.eways),
            "EwbDt": "2026-10-09 18:35:00",
            "EwbValidTill": "2026-10-10 23:59:00",
        }


@dataclass
class Env:
    client: httpx.AsyncClient
    db: Database
    keys: Keys
    portal: FakePortal = field(default_factory=FakePortal)
    secrets: FakeSecrets = field(default_factory=FakeSecrets)
    handlers: dict[str, Any] = field(
        default_factory=lambda: {
            **catalog_handlers(),
            **platform_handlers(),
            **purchase_orders.workflow_handlers(),
            **customer_orders.workflow_handlers(),
        }
    )

    # --- auth ----------------------------------------------------------------------------------------

    def auth(self, roles: list[str], scopes: list[str] | None = None, sub: str = "user-1") -> dict[str, str]:
        token = self.keys.token(roles=roles, facility_scopes=scopes if scopes is not None else ["*"], sub=sub)
        return {"Authorization": f"Bearer {token}"}

    @property
    def purchasing(self) -> dict[str, str]:
        return self.auth(["purchasing"], sub="buyer-1")

    @property
    def sales(self) -> dict[str, str]:
        return self.auth(["sales"], sub="seller-1")

    @property
    def accounts(self) -> dict[str, str]:
        return self.auth(["accounts"], sub="accounts-1")

    @property
    def supervisor(self) -> dict[str, str]:
        return self.auth(["supervisor"], sub="supervisor-1")

    @property
    def admin(self) -> dict[str, str]:
        return self.auth(["tenant_admin"], sub="admin-1")

    @property
    def viewer(self) -> dict[str, str]:
        return self.auth(["viewer"], sub="viewer-1")

    @property
    def operator(self) -> dict[str, str]:
        return self.auth(["operator"], sub="operator-1")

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
        for facility_id, code, region, gstin in (
            (WH1, "WH-01", "27", GSTIN_WH1),
            (WH2, "WH-02", "29", GSTIN_WH2),
        ):
            await self.event(
                "catalog.facility_created",
                {
                    "id": facility_id,
                    "code": code,
                    "name": f"Warehouse {code}",
                    "path": code,
                    "tax_id": gstin,
                    "address": address(region),
                    "status": "active",
                    "version": 1,
                },
            )
        for sku_id, code, item_type, uom, category, price, sale in (
            (BOLT, "BOLT", "raw_material", "EA", "GST18", "10.00", None),
            (FLOUR, "FLOUR", "raw_material", "KG", "GST5", "40.00", None),
            (WIDGET, "WIDGET", "finished", "EA", "GST18", None, "250.00"),
        ):
            await self.event(
                "catalog.sku_created",
                {
                    "id": sku_id,
                    "sku_code": code,
                    "name": code.title(),
                    "item_type": item_type,
                    "tracking_mode": "lot_quantity",
                    "base_uom_code": uom,
                    "tax_category": category,
                    "hsn_code": "7318",
                    "purchase_price": price,
                    "sale_price": sale,
                    "status": "active",
                    "version": 1,
                },
            )
        for supplier_id, code, region, status in (
            (ACME, "ACME", "27", "active"),
            (FARCO, "FARCO", "29", "active"),
            (OLDCO, "OLDCO", "27", "inactive"),
        ):
            await self.event(
                "catalog.supplier_created",
                {
                    "id": supplier_id,
                    "code": code,
                    "name": f"{code.title()} Ltd",
                    "tax_id": f"{region}AAACA1234A1Z5",
                    "address": address(region),
                    "currency": "INR",
                    "payment_terms_days": 30,
                    "status": status,
                    "version": 1,
                },
            )
        for customer_id, code, region, limit in (
            (HOMECO, "HOMECO", "27", None),
            (AWAYCO, "AWAYCO", "29", "10000.00"),
        ):
            await self.event(
                "catalog.customer_created",
                {
                    "id": customer_id,
                    "code": code,
                    "name": f"{code.title()} Pvt Ltd",
                    "tax_id": f"{region}AAACH1234B1Z2",
                    "billing_address": address(region),
                    "shipping_address": None,
                    "currency": "INR",
                    "payment_terms_days": 15,
                    "credit_limit": limit,
                    "status": "active",
                    "version": 1,
                },
            )

    async def outbox(self, event_type: str | None = None, topic: str | None = None) -> list[dict[str, Any]]:
        rows = await self.rows(
            "SELECT topic, event_type, payload FROM commerce.outbox ORDER BY occurred_at, id"
        )
        events = []
        for row in rows:
            body = json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"]
            body = body.get("payload", body)  # the stored envelope
            if (event_type is None or row["event_type"] == event_type) and (
                topic is None or row["topic"] == topic
            ):
                events.append({"type": row["event_type"], "topic": row["topic"], **body})
        return events

    # --- API ---------------------------------------------------------------------------------------------

    async def get(self, path: str, headers: dict[str, str] | None = None, **params: Any) -> httpx.Response:
        params = {k: v for k, v in params.items() if v is not None}
        return await self.client.get(API + path, headers=headers or self.admin, params=params)

    async def post(
        self, path: str, body: dict[str, Any] | None = None, headers: dict[str, str] | None = None
    ) -> httpx.Response:
        return await self.client.post(API + path, json=body or {}, headers=headers or self.admin)

    async def put(
        self, path: str, body: dict[str, Any], headers: dict[str, str] | None = None
    ) -> httpx.Response:
        return await self.client.put(API + path, json=body, headers=headers or self.admin)

    async def patch(
        self, path: str, body: dict[str, Any], headers: dict[str, str] | None = None
    ) -> httpx.Response:
        return await self.client.patch(API + path, json=body, headers=headers or self.admin)

    async def delete(self, path: str, headers: dict[str, str] | None = None) -> httpx.Response:
        return await self.client.delete(API + path, headers=headers or self.admin)

    async def rows(self, statement: str, **params: Any) -> list[dict[str, Any]]:
        async with self.db.session() as session:
            return [dict(r) for r in (await session.execute(text(statement), params)).mappings()]


def ok(response: httpx.Response, status: int = 200) -> dict[str, Any]:
    assert response.status_code == status, response.text
    return response.json()  # type: ignore[no-any-return]


def problem(response: httpx.Response, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body: dict[str, Any] = response.json()
    assert body["code"] == code, body
    return body
