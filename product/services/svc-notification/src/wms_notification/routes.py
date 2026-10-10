"""Notification API. Served under ``/api/notification/v1`` (prefix added by the app factory)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import text
from wms_common.auth import Principal
from wms_common.context import Ctx, CurrentPrincipal, Session, require_roles
from wms_common.outbox import enqueue_event

from . import __version__
from .handlers import SEND_EMAIL, EmailAddress
from .settings import COMMANDS_TOPIC

router = APIRouter(tags=["notification"])

AdminPrincipal = Depends(require_roles("tenant_admin", "platform_admin"))


class InfoResponse(BaseModel):
    service: str
    version: str
    tenant_id: UUID


class TestEmailRequest(BaseModel):
    to: EmailAddress
    locale: Literal["en", "hi", "ar"] = "en"


class Accepted(BaseModel):
    event_id: UUID


class Delivery(BaseModel):
    id: UUID
    event_id: UUID
    template: str
    recipients: list[str]
    subject: str
    status: Literal["sent", "failed", "skipped"]
    error: str | None
    created_at: datetime


@router.get("/info", summary="Service identity and the caller's tenant (proves token verification works)")
async def get_info(principal: CurrentPrincipal) -> InfoResponse:
    return InfoResponse(service="notification", version=__version__, tenant_id=principal.tenant_id)


@router.post(
    "/test-email",
    status_code=202,
    summary="Queue a test e-mail (outbox, Kafka, consumer, SMTP) to prove delivery works",
)
async def post_test_email(
    body: TestEmailRequest,
    ctx: Ctx,
    session: Session,
    principal: Principal = AdminPrincipal,
) -> Accepted:
    event_id = await enqueue_event(
        session,
        domain="notification",
        topic=COMMANDS_TOPIC,
        tenant_id=principal.tenant_id,
        event_type=SEND_EMAIL,
        aggregate_type="email",
        aggregate_id=str(uuid.uuid4()),
        payload={
            "to": [body.to],
            "template": "test_email",
            "locale": body.locale,
            "params": {"product": ctx.settings.product_name},  # type: ignore[attr-defined]
        },
        actor=principal.user_id,
    )
    return Accepted(event_id=event_id)


@router.get("/deliveries", summary="Recent e-mail deliveries for the caller's tenant")
async def list_deliveries(
    session: Session,
    principal: Principal = AdminPrincipal,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[Delivery]:
    rows = (
        (
            await session.execute(
                text(
                    "SELECT id, event_id, template, recipients, subject, status, error, created_at "
                    "FROM deliveries WHERE tenant_id = :t ORDER BY created_at DESC LIMIT :n"
                ),
                {"t": principal.tenant_id, "n": limit},
            )
        )
        .mappings()
        .all()
    )
    return [Delivery(**row) for row in rows]
