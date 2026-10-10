"""Handlers for ``wms.notification.commands``.

``notification.send_email`` mails given addresses (the admin test e-mail). ``notification.notify`` names an
audience instead (roles or users, facility, exclusions); the people come from the user directory and each gets
the mail in their own language. Delivery is at least once: a crash between sending and commit sends again.
"""

from __future__ import annotations

import json
import uuid
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.consumer import Envelope, Handler, Unprocessable

from .directory import Directory, Person
from .mail import Mailer, OutgoingEmail
from .templates import DEFAULT_LOCALE, render

SEND_EMAIL = "notification.send_email"
NOTIFY = "notification.notify"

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


class Audience(BaseModel):
    """Either named ``users`` or everyone holding one of ``roles``; both limited to people who can see one of
    ``facility_paths`` (when given), minus ``exclude``."""

    roles: list[Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")]] = Field(
        default=[], max_length=10
    )
    users: list[Annotated[str, StringConstraints(max_length=100)]] = Field(default=[], max_length=50)
    facility_paths: list[Annotated[str, StringConstraints(max_length=1000)]] = Field(
        default=[], max_length=10
    )
    exclude: list[Annotated[str, StringConstraints(max_length=100)]] = Field(default=[], max_length=50)


NotifyTemplate = Literal[
    "approval_needed", "qc_waiting", "outcome_approved", "outcome_rejected", "outcome_cancelled", "qc_failed"
]


class Notify(BaseModel):
    template: NotifyTemplate
    audience: Audience
    params: dict[str, Annotated[str, StringConstraints(max_length=2000)]] = Field(default_factory=dict)


def addressees(people: list[Person], audience: Audience) -> list[Person]:
    if audience.users:
        wanted = set(audience.users)
        chosen = [p for p in people if p.user_id in wanted]
    else:
        roles = set(audience.roles)
        chosen = [p for p in people if p.roles & roles]
    excluded = set(audience.exclude)
    return [p for p in chosen if p.user_id not in excluded and p.sees_any(audience.facility_paths)]


def make_handlers(
    mailer: Mailer,
    directory: Directory | None = None,
    *,
    product: str = "Warehouse Management",
    public_url: str = "http://localhost",
) -> dict[str, Handler]:
    async def notify(session: AsyncSession, envelope: Envelope) -> None:
        try:
            command = Notify.model_validate(envelope.payload)
        except ValidationError as exc:
            raise Unprocessable(f"invalid notify payload: {exc.error_count()} problem(s)") from exc
        if directory is None:
            raise RuntimeError("the user directory is not configured")
        if not command.audience.users and not command.audience.roles:
            raise Unprocessable("notify needs users or roles")
        params = {**command.params, "product": product}
        path = params.pop("path", "")
        if path.startswith("/app/"):
            params["link"] = public_url.rstrip("/") + path
        people = addressees(await directory.people(envelope.tenant_id), command.audience)
        for person in people:
            rendered = render(command.template, person.locale or DEFAULT_LOCALE, params)
            await mailer.send(OutgoingEmail([person.email], rendered.subject, rendered.text, rendered.html))
        await _record(
            session,
            envelope,
            template=command.template,
            recipients=[p.email for p in people],
            subject=render(command.template, DEFAULT_LOCALE, params).subject,
            status="sent" if people else "skipped",
        )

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

    return {SEND_EMAIL: send_email, NOTIFY: notify}


async def record_failure(session: AsyncSession, envelope: Envelope, error: str) -> None:
    """Dead-letter hook: keep a visible 'failed' entry so an admin can see that a mail never went out."""
    payload: dict[str, Any] = envelope.payload
    raw = payload.get("to")
    # a notify command names an audience, not addresses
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
