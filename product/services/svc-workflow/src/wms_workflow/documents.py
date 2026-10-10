"""What every workflow document shares: numbers, status changes, and asking inventory to post.

A document never changes stock itself. When a user posts, approves, ships… workflow emits
``workflow.posting_requested`` (one inventory transaction, idempotency key ``wf:<document>:<action>:<n>``)
and moves the document into a waiting status (``posting``, ``reserving``, ``shipping``…). Inventory
answers with the transaction's event or ``inventory.posting_rejected``; ``inventory_events`` applies the
answer only if it carries the key the document is waiting for (``pending_key``), so a late or repeated
answer is ignored. A rejection returns the document to where it was, with the problem in ``last_error``.

Every status change is also published as ``workflow.document_status_changed``; ``notify`` decides whether
it e-mails anyone.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.errors import Conflict, NotFound
from wms_common.outbox import enqueue_event

from . import notify, numbering
from .common import Row

POSTING_REQUESTED = "workflow.posting_requested"
STATUS_CHANGED = "workflow.document_status_changed"

# document type (as inventory records it) -> table, kind of number (see numbering; None = numbered by the
# service that owns it), not-found code
DOCUMENTS: dict[str, tuple[str, numbering.Kind | None, str]] = {
    "inbound_receipt": ("receipts", "receipt", "RECEIPT_NOT_FOUND"),
    "quality_inspection": ("inspections", "inspection", "INSPECTION_NOT_FOUND"),
    "stock_issue": ("issues", "issue", "ISSUE_NOT_FOUND"),
    "transfer": ("transfers", "transfer", "TRANSFER_NOT_FOUND"),
    "stock_correction": ("corrections", "correction", "CORRECTION_NOT_FOUND"),
    "customer_order": ("customer_orders", None, "CUSTOMER_ORDER_NOT_FOUND"),
    "dispatch": ("dispatches", "dispatch", "DISPATCH_NOT_FOUND"),
}


# Modules that follow another module's documents (customer orders follow their production issues).
AfterUpdate = Callable[[AsyncSession, Row, str], Awaitable[None]]
AFTER_UPDATE: dict[str, list[AfterUpdate]] = {}


class ProblemOut(BaseModel):
    """Why inventory refused the last posting request (codes as in the inventory API)."""

    code: str
    detail: str | None = None
    status: int | None = None
    extras: dict[str, Any] = {}
    at: datetime | None = None


async def next_number(
    session: AsyncSession, tenant_id: UUID, document_type: str, *, production: bool = False
) -> str:
    """The next number for a new document; a stock issue that makes a product is numbered as production."""
    kind = "production" if production else DOCUMENTS[document_type][1]
    assert kind is not None, f"{document_type} is not numbered by workflow"
    return await numbering.next_number(session, tenant_id, kind)


async def load(
    session: AsyncSession, document_type: str, tenant_id: UUID, document_id: UUID, *, lock: bool = False
) -> Row:
    table, _, not_found = DOCUMENTS[document_type]
    statement = f"SELECT * FROM workflow.{table} WHERE tenant_id = :t AND id = :i"  # noqa: S608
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


async def update(
    session: AsyncSession,
    document_type: str,
    row: Row,
    actor: str,
    values: Mapping[str, Any],
) -> Row:
    """Apply ``values`` (column names from our code), bump the version, publish a status change."""
    table = DOCUMENTS[document_type][0]
    sets = "".join(f"{column} = {placeholder(column, value)}, " for column, value in values.items())
    statement = (
        f"UPDATE workflow.{table} SET {sets}version = version + 1, updated_at = now(), "  # noqa: S608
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
        await status_changed(session, document_type, new, actor, previous=row["status"])
    for hook in AFTER_UPDATE.get(document_type, ()):
        await hook(session, new, actor)
    return new


async def status_changed(
    session: AsyncSession, document_type: str, row: Row, actor: str, *, previous: str | None
) -> None:
    await enqueue_event(
        session,
        domain="workflow",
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
        },
        actor=actor,
    )
    await notify.on_status(session, document_type, row, actor, previous)


async def request_posting(
    session: AsyncSession,
    actor: Principal | str,
    document_type: str,
    row: Row,
    *,
    action: str,
    transaction: dict[str, Any],
    status: str,
    values: Mapping[str, Any] | None = None,
) -> Row:
    """Ask inventory to post ``transaction`` for this document and wait in ``status``.

    ``actor`` is the acting user, or a ``system:…`` name for automatic actions (reservation expiry).
    """
    user = actor.user_id if isinstance(actor, Principal) else actor
    attempts = int(row["attempts"]) + 1
    key = f"wf:{row['id']}:{action}:{attempts}"
    body = {
        **transaction,
        "idempotency_key": key,
        "document_type": document_type,
        "document_id": str(row["id"]),
        "document_number": row["number"],
    }
    await enqueue_event(
        session,
        domain="workflow",
        tenant_id=row["tenant_id"],
        event_type=POSTING_REQUESTED,
        aggregate_type=document_type,
        aggregate_id=str(row["id"]),
        payload={"transaction": body},
        actor=user,
    )
    return await update(
        session,
        document_type,
        row,
        user,
        {**(values or {}), "status": status, "pending_key": key, "attempts": attempts, "last_error": None},
    )


def pending_action(row: Row) -> str | None:
    """The action of the request the document waits for (``wf:<id>:<action>:<n>``)."""
    key = row["pending_key"]
    parts = key.split(":") if key else []
    return parts[2] if len(parts) == 4 else None


def rejection(payload: Mapping[str, Any], occurred_at: str) -> dict[str, Any]:
    return {
        "code": payload.get("code") or "POSTING_REJECTED",
        "detail": payload.get("detail"),
        "status": payload.get("status"),
        "extras": payload.get("extras") or {},
        "at": occurred_at,
    }


def last_error(row: Row) -> ProblemOut | None:
    value = row["last_error"]
    return ProblemOut.model_validate(value) if value else None


def placeholder(column: str, value: Any) -> str:
    """Bind placeholder for ``column``; JSON values (dicts, lists) are cast to jsonb."""
    return f"CAST(:{column} AS jsonb)" if isinstance(value, dict | list) else f":{column}"


def jsonable(value: Any) -> Any:
    if isinstance(value, dict | list):
        return json.dumps(value, default=str)
    return value
