"""Local copies of another service's records, kept current from its events (no cross-schema reads).

Catalog events carry the full record, so applying one is an upsert. A row is only replaced by the same or a
newer ``version``, so a redelivered or late event can never roll a record back, and a resent catalog
(``POST /api/catalog/v1/admin/resend``) refreshes copies that missed fields or records.
``wms.catalog.events`` is compacted: a consumer that starts late still receives the latest state of every
record.

Each consuming service declares a pydantic model per copied table with just the fields it needs (plus
``id`` and ``version``); unknown payload fields are ignored.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .consumer import Envelope, Handler, Unprocessable

CATALOG_TOPIC = "wms.catalog.events"


class ReplicaRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    version: int


def upsert_handler(schema: str, table: str, model: type[ReplicaRecord]) -> Handler:
    columns = [name for name in model.model_fields if name != "id"]
    assignments = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns)
    statement = text(
        f"INSERT INTO {schema}.{table} (tenant_id, id, {', '.join(columns)}) "  # noqa: S608 - fixed names
        f"VALUES (:tenant_id, :id, {', '.join(':' + c for c in columns)}) "
        f"ON CONFLICT (tenant_id, id) DO UPDATE SET {assignments} "
        f"WHERE {schema}.{table}.version <= EXCLUDED.version"
    )

    async def handle(session: AsyncSession, envelope: Envelope) -> None:
        try:
            record = model.model_validate(envelope.payload)
        except ValidationError as exc:
            raise Unprocessable(f"invalid {table} payload: {exc.error_count()} problem(s)") from exc
        values: dict[str, Any] = record.model_dump()
        await session.execute(statement, {**values, "tenant_id": envelope.tenant_id})

    return handle


def catalog_handlers(
    schema: str, tables: Iterable[tuple[str, str, type[ReplicaRecord]]]
) -> dict[str, Handler]:
    """``tables``: (catalog aggregate, local table, model), e.g. ``("sku", "skus", SkuRecord)``."""
    handlers: dict[str, Handler] = {}
    for aggregate, table, model in tables:
        handler = upsert_handler(schema, table, model)
        handlers[f"catalog.{aggregate}_created"] = handler
        handlers[f"catalog.{aggregate}_updated"] = handler
    return handlers
