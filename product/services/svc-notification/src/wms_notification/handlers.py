"""Handlers for ``wms.notification.commands``."""

from __future__ import annotations

import json
import uuid
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.consumer import Envelope, Handler, Unprocessable

from .mail import Mailer, OutgoingEmail
from .templates import render

SEND_EMAIL = "notification.send_email"

EmailAddress = Annotated[
    str, StringConstraints(max_length=320, pattern=r"^[^@\s<>,;\"']{1,64}@[^@\s<>,;\"']{1,255}$")
]


class SendEmail(BaseModel):
    to: list[EmailAddress] = Field(min_length=1, max_length=20)
    template: Literal["test_email"]
    locale: str = Field(default="en", max_length=8)
    params: dict[str, str] = Field(default_factory=dict)


_RECORD = text(
    """
    INSERT INTO deliveries (id, tenant_id, event_id, template, recipients, subject, status, error)
    VALUES (:id, :tenant_id, :event_id, :template, CAST(:recipients AS jsonb), :subject, :status, :error)
    ON CONFLICT (event_id) DO UPDATE SET status = EXCLUDED.status, error = EXCLUDED.error
    """
)


async def _record(
    session: AsyncSession,
    envelope: Envelope,
    *,
    template: str,
    recipients: list[str],
    subject: str,
    status: str,
    error: str | None = None,
) -> None:
    await session.execute(
        _RECORD,
        {
            "id": uuid.uuid4(),
            "tenant_id": envelope.tenant_id,
            "event_id": envelope.event_id,
            "template": template,
            "recipients": json.dumps(recipients),
            "subject": subject,
            "status": status,
            "error": error,
        },
    )


def make_handlers(mailer: Mailer) -> dict[str, Handler]:
    async def send_email(session: AsyncSession, envelope: Envelope) -> None:
        try:
            command = SendEmail.model_validate(envelope.payload)
        except ValidationError as exc:
            raise Unprocessable(f"invalid send_email payload: {exc.error_count()} problem(s)") from exc
        rendered = render(command.template, command.locale, command.params)
        await mailer.send(OutgoingEmail(command.to, rendered.subject, rendered.text, rendered.html))
        await _record(
            session,
            envelope,
            template=command.template,
            recipients=command.to,
            subject=rendered.subject,
            status="sent",
        )

    return {SEND_EMAIL: send_email}


async def record_failure(session: AsyncSession, envelope: Envelope, error: str) -> None:
    """Dead-letter hook: keep a visible 'failed' entry so an admin can see that a mail never went out."""
    payload: dict[str, Any] = envelope.payload
    raw = payload.get("to")
    recipients = raw if isinstance(raw, list) else []
    await _record(
        session,
        envelope,
        template=str(payload.get("template", "unknown")),
        recipients=[str(r) for r in recipients][:20],
        subject="",
        status="failed",
        error=error,
    )
