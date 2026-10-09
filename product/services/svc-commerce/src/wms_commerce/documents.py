"""What every commerce document shares: loading, status rules, versioned updates, history and events.

Every status change is recorded in ``document_history`` and published as
``commerce.document_status_changed`` (for notifications).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.errors import Conflict, NotFound
from wms_common.outbox import enqueue_event

from .common import Row

STATUS_CHANGED = "commerce.document_status_changed"

# document type -> (table, not-found code)
DOCUMENTS: dict[str, tuple[str, str]] = {
    "purchase_order": ("purchase_orders", "PURCHASE_ORDER_NOT_FOUND"),
    "supplier_bill": ("supplier_bills", "BILL_NOT_FOUND"),
    "customer_order": ("customer_orders", "CUSTOMER_ORDER_NOT_FOUND"),
    "sales_invoice": ("sales_invoices", "INVOICE_NOT_FOUND"),
    "payment": ("payments", "PAYMENT_NOT_FOUND"),
}


class HistoryOut(BaseModel):
    action: str
    from_status: str | None
    to_status: str
    note: str | None
    actor: str
    at: datetime


async def load(
    session: AsyncSession, document_type: str, tenant_id: UUID, document_id: UUID, *, lock: bool = False
) -> Row:
    table, not_found = DOCUMENTS[document_type]
    statement = f"SELECT * FROM commerce.{table} WHERE tenant_id = :t AND id = :i"  # noqa: S608
    if lock:
        statement += " FOR UPDATE"
    row = (
        (await session.execute(text(statement), {"t": tenant_id, "i": document_id})).mappings().one_or_none()
    )
    if row is None:
        raise NotFound("Document not found", code=not_found)
    return row


def require_status(row: Row, *allowed: str) -> None:
    if row["status"] not in allowed:
        raise Conflict(
            f"Not possible while the document is {row['status']}",
            code="INVALID_STATUS",
            extras={"status": row["status"], "allowed": list(allowed)},
        )


def jsonable(value: Any) -> Any:
    if isinstance(value, dict | list):
        return json.dumps(value, default=_default)
    return value


def _default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    return str(value)


def placeholder(column: str, value: Any) -> str:
    return f"CAST(:{column} AS jsonb)" if isinstance(value, dict | list) else f":{column}"


async def insert(
    session: AsyncSession, document_type: str, principal: Principal, columns: Mapping[str, Any]
) -> Row:
    """A new document by ``principal``; its creation opens the history."""
    table = DOCUMENTS[document_type][0]
    names = ", ".join(columns)
    values = ", ".join(placeholder(k, v) for k, v in columns.items())
    statement = (
        f"INSERT INTO commerce.{table} (tenant_id, {names}, created_by, updated_by) "  # noqa: S608
        f"VALUES (:_t, {values}, :_a, :_a) RETURNING *"
    )
    params = {k: jsonable(v) for k, v in columns.items()}
    row = (
        (
            await session.execute(
                text(statement), {**params, "_t": principal.tenant_id, "_a": principal.user_id}
            )
        )
        .mappings()
        .one()
    )
    await status_changed(session, document_type, row, principal.user_id, previous=None, action="create")
    return row


async def update(
    session: AsyncSession,
    document_type: str,
    row: Row,
    actor: str,
    values: Mapping[str, Any],
    *,
    action: str | None = None,
    note: str | None = None,
) -> Row:
    """Apply ``values``, bump the version; a status change is recorded and published."""
    table = DOCUMENTS[document_type][0]
    sets = "".join(f"{column} = {placeholder(column, value)}, " for column, value in values.items())
    statement = (
        f"UPDATE commerce.{table} SET {sets}version = version + 1, updated_at = now(), "  # noqa: S608
        "updated_by = :_actor WHERE tenant_id = :_t AND id = :_id RETURNING *"
    )
    params = {k: jsonable(v) for k, v in values.items()}
    new = (
        (
            await session.execute(
                text(statement), {**params, "_actor": actor, "_t": row["tenant_id"], "_id": row["id"]}
            )
        )
        .mappings()
        .one()
    )
    if new["status"] != row["status"]:
        await status_changed(
            session,
            document_type,
            new,
            actor,
            previous=row["status"],
            action=action or new["status"],
            note=note,
        )
    return new


async def record(
    session: AsyncSession, document_type: str, row: Row, actor: str, *, action: str, note: str | None = None
) -> None:
    """A history entry for something that happened without a status change (an IRN came back…)."""
    await session.execute(
        text(
            "INSERT INTO commerce.document_history (tenant_id, document_type, document_id, action, "
            "from_status, to_status, note, actor) VALUES (:t, :dt, :d, :a, :s, :s, :n, :actor)"
        ),
        {
            "t": row["tenant_id"],
            "dt": document_type,
            "d": row["id"],
            "a": action,
            "s": row["status"],
            "n": note,
            "actor": actor,
        },
    )


async def status_changed(
    session: AsyncSession,
    document_type: str,
    row: Row,
    actor: str,
    *,
    previous: str | None,
    action: str,
    note: str | None = None,
) -> None:
    await session.execute(
        text(
            "INSERT INTO commerce.document_history (tenant_id, document_type, document_id, action, "
            "from_status, to_status, note, actor) VALUES (:t, :dt, :d, :a, :f, :s, :n, :actor)"
        ),
        {
            "t": row["tenant_id"],
            "dt": document_type,
            "d": row["id"],
            "a": action,
            "f": previous,
            "s": row["status"],
            "n": note,
            "actor": actor,
        },
    )
    await enqueue_event(
        session,
        domain="commerce",
        tenant_id=row["tenant_id"],
        event_type=STATUS_CHANGED,
        aggregate_type=document_type,
        aggregate_id=str(row["id"]),
        payload={
            "document_type": document_type,
            "id": str(row["id"]),
            "number": row["number"],
            "status": row["status"],
            "previous_status": previous,
            "action": action,
        },
        actor=actor,
    )


async def history(session: AsyncSession, document_type: str, row: Row) -> list[HistoryOut]:
    rows = await session.execute(
        text(
            "SELECT action, from_status, to_status, note, actor, at FROM commerce.document_history "
            "WHERE tenant_id = :t AND document_type = :dt AND document_id = :d ORDER BY id"
        ),
        {"t": row["tenant_id"], "dt": document_type, "d": row["id"]},
    )
    return [HistoryOut.model_validate(dict(r)) for r in rows.mappings()]
