"""Postings requested by the workflow service over Kafka (decision Q24: no direct calls between them).

``workflow.posting_requested`` carries one inventory transaction (the same body as ``POST /transactions``)
for a workflow document; the envelope's ``actor`` is the user who acted, and is recorded as such. The
answer is the transaction's normal event (``inventory.stock_received`` …, with the document reference), or
``inventory.posting_rejected`` with the problem code when the posting is refused. Nothing is posted in
that case. Workflow authorizes the user (roles, facility scope) before it asks.

Redelivery is harmless twice over: the inbox skips a known event, and the idempotency key returns the
stored result without posting (or emitting) again.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import SERVICE_ROLE, Principal
from wms_common.consumer import Envelope, Handler, Unprocessable
from wms_common.errors import ProblemError
from wms_common.outbox import enqueue_event
from wms_common.scopes import FacilityScopes

from .models import TransactionIn
from .transactions import execute

WORKFLOW_TOPIC = "wms.workflow.events"
POSTING_REQUESTED = "workflow.posting_requested"
POSTING_REJECTED = "inventory.posting_rejected"

_TRANSACTION: TypeAdapter[Any] = TypeAdapter(TransactionIn)


def _principal(envelope: Envelope) -> Principal:
    return Principal(
        user_id=envelope.actor or "workflow",
        tenant_id=envelope.tenant_id,
        roles=frozenset({SERVICE_ROLE}),
        scopes=FacilityScopes(["*"]),
        issuer=WORKFLOW_TOPIC,
    )


async def handle_posting_request(session: AsyncSession, envelope: Envelope) -> None:
    raw = envelope.payload.get("transaction")
    if not isinstance(raw, dict) or not isinstance(raw.get("idempotency_key"), str):
        raise Unprocessable("posting request without a transaction or idempotency key")
    principal = _principal(envelope)
    try:
        body = _TRANSACTION.validate_python(raw)
    except ValidationError as exc:
        errors = [{"loc": [str(p) for p in e["loc"]], "msg": e["msg"]} for e in exc.errors()]
        problem = ProblemError("The posting request is invalid", status=422, code="VALIDATION_ERROR")
        await _reject(session, principal, raw, problem, {"errors": errors})
        return
    try:
        async with session.begin_nested():
            await execute(session, principal, body)
    except ProblemError as exc:
        await _reject(session, principal, raw, exc, exc.extras)


async def _reject(
    session: AsyncSession,
    principal: Principal,
    raw: dict[str, Any],
    problem: ProblemError,
    extras: dict[str, Any],
) -> None:
    document_id = raw.get("document_id")
    await enqueue_event(
        session,
        domain="inventory",
        tenant_id=principal.tenant_id,
        event_type=POSTING_REJECTED,
        aggregate_type="posting_request",
        aggregate_id=str(raw["idempotency_key"]),
        key=str(document_id) if document_id else None,
        payload={
            "idempotency_key": raw["idempotency_key"],
            "kind": raw.get("kind"),
            "document_type": raw.get("document_type"),
            "document_id": str(UUID(str(document_id))) if _uuid(document_id) else None,
            "status": problem.status,
            "code": problem.code,
            "detail": problem.detail or problem.title,
            "extras": extras,
        },
        actor=principal.user_id,
    )


def _uuid(value: object) -> bool:
    try:
        UUID(str(value))
    except ValueError:
        return False
    return value is not None


def workflow_handlers() -> dict[str, Handler]:
    return {POSTING_REQUESTED: handle_posting_request}
