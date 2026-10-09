"""Scan actions (P2-Q02): what a scanned code does inside a workflow document.

Every scan carries an ``Idempotency-Key`` (the device makes one per scan), so a scan queued offline and
sent again, or sent twice by a flaky network, acts once: a repeat with the same body returns the stored
result (header ``Idempotent-Replayed: true``); the same key with a different body is refused. Refused scans
are not stored, so resending one after fixing the cause works. Every accepted scan is logged (who, what,
which document, when it was scanned on the device).

The scanner resolves a code with the QR service first (what it is, where it is); these endpoints then act
on the document the operator is working on. Stock never changes here: the documents post to inventory as
usual (complete, fulfil, ship, receive).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Query, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import Conflict

from . import dispatches, inspections, issues, receipts, transfers
from .common import Body, Inspector, LimitQuery, Operator, Quantity, Reader, Row, StockCode

router = APIRouter(tags=["scan"])
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9._:-]{8,128}$")]
Action = Literal["qc", "pick", "dispatch_pick", "transfer_add", "transfer_confirm"]
_VISIBLE: dict[str, Callable[[AsyncSession, Principal, UUID], Awaitable[Row]]] = {
    dispatches.DOC: dispatches.visible,
    inspections.DOC: inspections.visible,
    issues.DOC: issues.visible,
    receipts.DOC: receipts.visible,
    transfers.DOC: transfers.visible,
}


class _Scan(Body):
    code: StockCode
    scanned_at: datetime | None = None  # when the device scanned it (offline queues send later)


class QcScan(_Scan, inspections.ScanDecision):
    inspection_id: UUID | None = None  # None = the oldest open inspection holding the code


class PickScan(_Scan):
    issue_id: UUID
    quantity: Quantity | None = None  # None = everything left to pick from the scanned stock


class DispatchPickScan(_Scan):
    dispatch_id: UUID
    quantity: Quantity | None = None  # None = everything left to pick from the scanned stock


class TransferAddScan(_Scan):
    transfer_id: UUID
    stock_item_id: UUID  # from resolving the code with the QR service
    sku_id: UUID
    quantity: Quantity
    qc_status: transfers.QcStatus = "passed"


class TransferConfirmScan(_Scan):
    transfer_id: UUID


class ScanResult(BaseModel):
    action: Action
    code: str
    document_type: str
    document_id: UUID
    number: str
    status: str
    version: int
    detail: dict[str, Any]


class ScanLogEntry(BaseModel):
    action: Action
    code: str
    actor: str
    document_type: str | None
    document_id: UUID | None
    scanned_at: datetime | None
    created_at: datetime


def _hash(action: str, body: BaseModel) -> str:
    raw = json.dumps({"action": action, **body.model_dump(mode="json")}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


async def _replayed(
    session: AsyncSession, principal: Principal, key: str, action: str, body: BaseModel, response: Response
) -> ScanResult | None:
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(CAST(:t AS text) || ':scan:' || :k))"),
        {"t": principal.tenant_id, "k": key},
    )
    stored = (
        (
            await session.execute(
                text("SELECT * FROM workflow.scan_log WHERE tenant_id = :t AND idempotency_key = :k"),
                {"t": principal.tenant_id, "k": key},
            )
        )
        .mappings()
        .one_or_none()
    )
    if stored is None:
        return None
    if stored["request_hash"] != _hash(action, body) or stored["actor"] != principal.user_id:
        raise Conflict("This idempotency key was used for a different scan", code="IDEMPOTENCY_KEY_REUSED")
    response.headers["Idempotent-Replayed"] = "true"
    return ScanResult.model_validate(stored["response"])


async def _record(
    session: AsyncSession,
    principal: Principal,
    key: str,
    action: Action,
    body: _Scan,
    document_type: str,
    row: Row,
    detail: dict[str, Any],
) -> ScanResult:
    result = ScanResult(
        action=action,
        code=body.code,
        document_type=document_type,
        document_id=row["id"],
        number=row["number"],
        status=row["status"],
        version=row["version"],
        detail=detail,
    )
    await session.execute(
        text(
            "INSERT INTO workflow.scan_log (tenant_id, idempotency_key, action, request_hash, code, actor, "
            "document_type, document_id, response, scanned_at) VALUES (:t, :k, :a, :h, :c, :u, :dt, :di, "
            "CAST(:r AS jsonb), :s)"
        ),
        {
            "t": principal.tenant_id,
            "k": key,
            "a": action,
            "h": _hash(action, body),
            "c": body.code,
            "u": principal.user_id,
            "dt": document_type,
            "di": row["id"],
            "r": result.model_dump_json(),
            "s": body.scanned_at,
        },
    )
    return result


@router.post("/scan/qc", summary="Pass or fail the QC lines a scanned code stands for")
async def scan_qc(
    body: QcScan, principal: Inspector, session: Session, response: Response, idempotency_key: IdempotencyKey
) -> ScanResult:
    if (replay := await _replayed(session, principal, idempotency_key, "qc", body, response)) is not None:
        return replay
    decision = inspections.ScanDecision(
        decision=body.decision, quantity=body.quantity, reason_code=body.reason_code, notes=body.notes
    )
    row, line_nos = await inspections.scan_decide(session, principal, body.code, decision, body.inspection_id)
    undecided = (
        await session.execute(
            text(
                "SELECT count(*) FROM workflow.inspection_lines "
                "WHERE tenant_id = :t AND inspection_id = :i AND passed_quantity IS NULL"
            ),
            {"t": row["tenant_id"], "i": row["id"]},
        )
    ).scalar_one()
    detail = {"line_nos": line_nos, "undecided": int(undecided)}
    return await _record(session, principal, idempotency_key, "qc", body, inspections.DOC, row, detail)


@router.post("/scan/pick", summary="Confirm picking scanned stock for an approved issue")
async def scan_pick(
    body: PickScan, principal: Operator, session: Session, response: Response, idempotency_key: IdempotencyKey
) -> ScanResult:
    if (replay := await _replayed(session, principal, idempotency_key, "pick", body, response)) is not None:
        return replay
    row, picked = await issues.scan_pick(session, principal, body.issue_id, body.code, body.quantity)
    left = sum(
        Decimal(r["open_quantity"]) - Decimal(r["picked_quantity"])
        for r in await issues.reservations(session, row, active_only=True)
    )
    detail = {"picked": picked, "left_to_pick": str(left)}
    return await _record(session, principal, idempotency_key, "pick", body, issues.DOC, row, detail)


@router.post("/scan/dispatch-pick", summary="Confirm picking scanned stock for a dispatch")
async def scan_dispatch_pick(
    body: DispatchPickScan,
    principal: Operator,
    session: Session,
    response: Response,
    idempotency_key: IdempotencyKey,
) -> ScanResult:
    if (
        replay := await _replayed(session, principal, idempotency_key, "dispatch_pick", body, response)
    ) is not None:
        return replay
    row, picked = await dispatches.scan_pick(session, principal, body.dispatch_id, body.code, body.quantity)
    detail = {"picked": picked, "left_to_pick": str(await dispatches.left_to_pick(session, row))}
    return await _record(
        session, principal, idempotency_key, "dispatch_pick", body, dispatches.DOC, row, detail
    )


@router.post("/scan/transfer-add", summary="Add scanned stock to a draft transfer")
async def scan_transfer_add(
    body: TransferAddScan,
    principal: Operator,
    session: Session,
    response: Response,
    idempotency_key: IdempotencyKey,
) -> ScanResult:
    if (
        replay := await _replayed(session, principal, idempotency_key, "transfer_add", body, response)
    ) is not None:
        return replay
    row = await transfers.scan_add(
        session,
        principal,
        body.transfer_id,
        code=body.code,
        stock_item_id=body.stock_item_id,
        sku_id=body.sku_id,
        quantity=body.quantity,
        qc_status=body.qc_status,
    )
    detail = {"quantity": str(body.quantity)}
    return await _record(
        session, principal, idempotency_key, "transfer_add", body, transfers.DOC, row, detail
    )


@router.post("/scan/transfer-confirm", summary="Confirm that scanned in-transit stock arrived")
async def scan_transfer_confirm(
    body: TransferConfirmScan,
    principal: Operator,
    session: Session,
    response: Response,
    idempotency_key: IdempotencyKey,
) -> ScanResult:
    if (
        replay := await _replayed(session, principal, idempotency_key, "transfer_confirm", body, response)
    ) is not None:
        return replay
    row, matched = await transfers.scan_confirm(session, principal, body.transfer_id, body.code)
    unconfirmed = (
        await session.execute(
            text(
                "SELECT count(*) FROM workflow.transfer_transit WHERE tenant_id = :t AND transfer_id = :i "
                "AND status = 'in_transit' AND confirmed_at IS NULL"
            ),
            {"t": row["tenant_id"], "i": row["id"]},
        )
    ).scalar_one()
    detail = {"confirmed": matched, "unconfirmed": int(unconfirmed)}
    return await _record(
        session, principal, idempotency_key, "transfer_confirm", body, transfers.DOC, row, detail
    )


@router.get("/scan/log", summary="Scans recorded on a document (audit), newest first")
async def scan_log(
    principal: Reader,
    session: Session,
    document_type: Annotated[str, Query(pattern=r"^[a-z_]{1,40}$")],
    document_id: UUID,
    limit: LimitQuery = 100,
) -> list[ScanLogEntry]:
    check = _VISIBLE.get(document_type)
    if check is None:
        return []
    await check(session, principal, document_id)
    rows = await session.execute(
        text(
            "SELECT * FROM workflow.scan_log WHERE tenant_id = :t AND document_id = :d "
            "ORDER BY created_at DESC LIMIT :l"
        ),
        {"t": principal.tenant_id, "d": document_id, "l": limit},
    )
    return [ScanLogEntry.model_validate(dict(r)) for r in rows.mappings()]
