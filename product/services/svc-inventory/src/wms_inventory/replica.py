"""Local copy of catalog master data, fed by ``wms.catalog.events``.

Catalog events carry the full record, so each handler is an upsert. A row is only replaced by a newer
``version``, so a redelivered or late event can never roll a record back. The topic is compacted: a
consumer that starts late still receives the latest state of every record.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.consumer import Envelope, Handler, Unprocessable

CATALOG_TOPIC = "wms.catalog.events"


class _Event(BaseModel):
    model_config = ConfigDict(extra="ignore")


class UomEvent(_Event):
    id: str
    code: str
    decimal_places: int
    status: str
    version: int


class SkuEvent(_Event):
    id: str
    sku_code: str
    name: str
    tracking_mode: str
    serialize_on: str | None
    base_uom_code: str
    shelf_life_days: int | None
    default_block_size: int | None
    requires_qc: bool
    re_qc_on_transfer: bool
    status: str
    version: int


class FacilityEvent(_Event):
    id: str
    code: str
    name: str
    type: str
    path: str
    status: str
    version: int


class StoreEvent(_Event):
    id: str
    code: str
    name: str
    kind_code: str
    allocatable: bool
    is_default: bool
    status: str
    version: int


def _upsert(table: str, model: type[_Event]) -> Handler:
    columns = [name for name in model.model_fields if name != "id"]
    assignments = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns)
    statement = text(
        f"INSERT INTO inventory.{table} (tenant_id, id, {', '.join(columns)}) "  # noqa: S608 - fixed names
        f"VALUES (:tenant_id, :id, {', '.join(':' + c for c in columns)}) "
        f"ON CONFLICT (tenant_id, id) DO UPDATE SET {assignments} "
        f"WHERE inventory.{table}.version < EXCLUDED.version"
    )

    async def handle(session: AsyncSession, envelope: Envelope) -> None:
        try:
            record = model.model_validate(envelope.payload)
        except ValidationError as exc:
            raise Unprocessable(f"invalid {table} payload: {exc.error_count()} problem(s)") from exc
        values: dict[str, Any] = record.model_dump()
        await session.execute(statement, {**values, "tenant_id": envelope.tenant_id})

    return handle


def catalog_handlers() -> dict[str, Handler]:
    handlers: dict[str, Handler] = {}
    for aggregate, table, model in (
        ("uom", "uoms", UomEvent),
        ("sku", "skus", SkuEvent),
        ("facility", "facilities", FacilityEvent),
        ("store", "stores", StoreEvent),
    ):
        handler = _upsert(table, model)
        handlers[f"catalog.{aggregate}_created"] = handler
        handlers[f"catalog.{aggregate}_updated"] = handler
    return handlers
