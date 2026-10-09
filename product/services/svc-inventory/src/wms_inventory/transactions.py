"""``POST /transactions``: the single command that changes stock, plus the allocation preview.

Idempotency: the client's ``idempotency_key`` is unique per tenant. Repeating a request with the same key
and the same body returns the stored result (``200``, header ``Idempotent-Replayed: true``) without posting
again; the same key with a different body is refused (``409 IDEMPOTENCY_KEY_REUSED``). A request that fails
leaves nothing behind, so it can be retried with the same key.

Roles: documents (receipts, QC, issues, transfers) are posted by the workflow service, normally through
``workflow.posting_requested`` events (``workflow_requests``) and otherwise with its service account; stock
corrections (``adjustment``) may also be posted by supervisors and administrators, with a reason.
"""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Body, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import Conflict, Forbidden, NotFound
from wms_common.outbox import enqueue_event

from . import kinds, occupancy, transfers
from .allocation import PreviewIn, PreviewOut, allocate
from .common import ADJUST_ROLES, SERVICE_ROLES, Catalog, Poster, Reader
from .models import TransactionIn, TransactionOut
from .posting import Posting

router = APIRouter(tags=["transactions"])

_POST: dict[str, Callable[[Posting, Any], Awaitable[None]]] = {
    "receipt": kinds.post_receipt,
    "qc": kinds.post_qc,
    "consumption": kinds.post_consumption,
    "adjustment": kinds.post_adjustment,
    "serialize": kinds.post_serialize,
    "reserve": kinds.post_reserve,
    "release": kinds.post_release,
    "dispatch": kinds.post_dispatch,
    "transfer_out": transfers.post_transfer_out,
    "transfer_in": transfers.post_transfer_in,
}

_EVENTS = {
    "receipt": "inventory.stock_received",
    "consumption": "inventory.stock_consumed",
    "adjustment": "inventory.adjusted",
    "serialize": "inventory.units_serialized",
    "reserve": "inventory.stock_reserved",
    "release": "inventory.reservation_released",
    "dispatch": "inventory.stock_dispatched",
    "transfer_out": "inventory.transfer_shipped",
    "transfer_in": "inventory.transfer_received",
}


def _allowed(principal: Principal, kind: str) -> None:
    roles = ADJUST_ROLES if kind == "adjustment" else SERVICE_ROLES
    if not principal.has_any_role(*roles):
        raise Forbidden(
            "Stock is changed through documents; your role may not post this directly",
            code="ROLE_NOT_ALLOWED",
            extras={"kind": kind},
        )


@router.post("/transactions", status_code=201, summary="Post a stock transaction (idempotent)")
async def post_transaction(
    body: Annotated[TransactionIn, Body()],
    principal: Poster,
    session: Session,
    response: Response,
) -> TransactionOut:
    _allowed(principal, body.kind)
    out, replayed = await execute(session, principal, body)
    if replayed:
        response.status_code = 200
        response.headers["Idempotent-Replayed"] = "true"
    return out


async def execute(session: AsyncSession, principal: Principal, body: Any) -> tuple[TransactionOut, bool]:
    """Post ``body`` (a ``TransactionIn``) in the caller's transaction. Returns the result and whether it
    is the stored result of an earlier request with the same key (nothing was posted this time)."""
    request_hash = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
    occurred_at = datetime.now(UTC)
    transaction_id = uuid4()
    claimed = (
        await session.execute(
            text(
                "INSERT INTO inventory.transactions (tenant_id, id, idempotency_key, kind, document_type, "
                "document_id, document_number, reason, request_hash, actor, occurred_at) "
                "VALUES (:t, :id, :key, :kind, :dt, :di, :dn, :reason, :hash, :actor, :at) "
                "ON CONFLICT (tenant_id, idempotency_key) DO NOTHING RETURNING id"
            ),
            {
                "t": principal.tenant_id,
                "id": transaction_id,
                "key": body.idempotency_key,
                "kind": body.kind,
                "dt": body.document_type,
                "di": body.document_id,
                "dn": body.document_number,
                "reason": body.reason,
                "hash": request_hash,
                "actor": principal.user_id,
                "at": occurred_at,
            },
        )
    ).scalar_one_or_none()
    if claimed is None:
        return await _replay(session, principal, body.idempotency_key, request_hash), True

    posting = Posting(
        session,
        principal,
        transaction_id=transaction_id,
        kind=body.kind,
        document_type=body.document_type,
        document_id=body.document_id,
        occurred_at=occurred_at,
    )
    await posting.lock_skus(await kinds.skus_of(posting, body))
    await _POST[body.kind](posting, body)

    out = TransactionOut(
        id=transaction_id,
        kind=body.kind,
        idempotency_key=body.idempotency_key,
        document_type=body.document_type,
        document_id=body.document_id,
        document_number=body.document_number,
        reason=body.reason,
        occurred_at=occurred_at,
        movements=posting.movements,
        packs=posting.packs,
        stock_items=posting.items,
        reservations=posting.reservations,
        transit=posting.transit,
        supplier_codes=posting.supplier_codes,
    )
    await session.execute(
        text(
            "UPDATE inventory.transactions SET result = CAST(:r AS jsonb) WHERE tenant_id = :t AND id = :id"
        ),
        {"r": out.model_dump_json(), "t": principal.tenant_id, "id": transaction_id},
    )
    await _emit(session, principal, out)
    positions = {(m.facility_id, m.store_id) for m in out.movements}
    positions |= {(t.to_facility_id, t.to_store_id) for t in out.transit}
    await occupancy.publish(
        session, principal.tenant_id, positions, actor=principal.user_id, as_of=occurred_at
    )
    return out, False


async def _replay(session: AsyncSession, principal: Principal, key: str, request_hash: str) -> TransactionOut:
    row = (
        (
            await session.execute(
                text(
                    "SELECT request_hash, result FROM inventory.transactions "
                    "WHERE tenant_id = :t AND idempotency_key = :k"
                ),
                {"t": principal.tenant_id, "k": key},
            )
        )
        .mappings()
        .one()
    )
    if row["request_hash"] != request_hash or row["result"] is None:
        raise Conflict(
            "This idempotency key was already used for a different request", code="IDEMPOTENCY_KEY_REUSED"
        )
    return TransactionOut.model_validate(row["result"])


async def _emit(session: AsyncSession, principal: Principal, out: TransactionOut) -> None:
    payload = out.model_dump(mode="json")
    batches: list[tuple[str, dict[str, Any]]] = []
    if out.kind == "qc":
        for status, event in (("passed", "inventory.qc_passed"), ("failed", "inventory.qc_failed")):
            moved = [m for m in payload["movements"] if m["to_status"] == status]
            if moved:
                batches.append((event, {**payload, "movements": moved}))
    else:
        batches.append((_EVENTS[out.kind], payload))
    for event_type, body in batches:
        await enqueue_event(
            session,
            domain="inventory",
            tenant_id=principal.tenant_id,
            event_type=event_type,
            aggregate_type="transaction",
            aggregate_id=str(out.id),
            payload=body,
            actor=principal.user_id,
        )


@router.get("/transactions/{transaction_id}", summary="A posted transaction and what it changed")
async def get_transaction(transaction_id: UUID, principal: Reader, session: Session) -> TransactionOut:
    result = (
        await session.execute(
            text("SELECT result FROM inventory.transactions WHERE tenant_id = :t AND id = :i"),
            {"t": principal.tenant_id, "i": transaction_id},
        )
    ).scalar_one_or_none()
    if result is None:
        raise NotFound("Transaction not found", code="TRANSACTION_NOT_FOUND")
    out = TransactionOut.model_validate(result)
    catalog = Catalog(session, principal.tenant_id)
    for facility_id in {m.facility_id for m in out.movements}:
        principal.require_facility((await catalog.facility(facility_id)).path)
    return out


@router.post("/allocations/preview", summary="FEFO/FIFO picks for a quantity (nothing is reserved)")
async def preview_allocation(body: PreviewIn, principal: Reader, session: Session) -> PreviewOut:
    return await allocate(session, principal, Catalog(session, principal.tenant_id), body)
