"""The command consumer's handler with the real database and a fake mailer."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import pytest
from sqlalchemy import text
from wms_common.consumer import EventProcessor
from wms_common.db import Database
from wms_common.kafka import Headers, Message
from wms_common.testing import TENANT

from wms_notification.handlers import SEND_EMAIL, make_handlers, record_failure
from wms_notification.mail import OutgoingEmail, build_message


@dataclass
class FakeMailer:
    sent: list[OutgoingEmail] = field(default_factory=list)
    error: Exception | None = None

    async def send(self, message: OutgoingEmail) -> None:
        if self.error:
            raise self.error
        self.sent.append(message)


@dataclass
class FakeDead:
    sent: list[dict[str, object]] = field(default_factory=list)

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def publish(self, topic: str, key: bytes, value: bytes, headers: Headers) -> None:
        self.sent.append(json.loads(value))


@pytest.fixture
async def db(pg_url: str) -> AsyncIterator[Database]:
    database = Database(pg_url)
    async with database.session() as session:
        await session.execute(text("TRUNCATE notification.inbox, notification.deliveries"))
    yield database
    await database.dispose()


async def no_sleep(_: float) -> None:
    return None


def command(payload: dict[str, object], event_id: uuid.UUID | None = None) -> Message:
    envelope = {
        "event_id": str(event_id or uuid.uuid4()),
        "event_type": SEND_EMAIL,
        "occurred_at": "2026-10-06T00:00:00+00:00",
        "tenant_id": TENANT,
        "actor": "user-1",
        "schema_version": 1,
        "payload": payload,
    }
    return Message("wms.notification.commands", b"k", json.dumps(envelope).encode(), {})


def processor(db: Database, mailer: FakeMailer, dead: FakeDead) -> EventProcessor:
    return EventProcessor(
        db,
        consumer="notification",
        handlers=make_handlers(mailer),
        dead_letter=dead,
        on_dead_letter=record_failure,
        max_attempts=2,
        sleep=no_sleep,
    )


async def deliveries(db: Database) -> list[dict[str, object]]:
    async with db.session() as session:
        result = await session.execute(
            text("SELECT status, recipients, subject, error FROM notification.deliveries")
        )
        return [dict(r) for r in result.mappings()]


GOOD = {
    "to": ["ops@example.com"],
    "template": "test_email",
    "locale": "ar",
    "params": {"product": "Stockgate"},
}


async def test_a_command_sends_one_mail_and_logs_it(db: Database) -> None:
    mailer, dead = FakeMailer(), FakeDead()
    message = command(GOOD)

    assert (await processor(db, mailer, dead).process(message)).status == "handled"
    assert (await processor(db, mailer, dead).process(message)).status == "duplicate"

    assert len(mailer.sent) == 1 and mailer.sent[0].to == ["ops@example.com"]
    assert (
        "Stockgate" in mailer.sent[0].subject and mailer.sent[0].html and 'dir="rtl"' in mailer.sent[0].html
    )
    rows = await deliveries(db)
    assert len(rows) == 1 and rows[0]["status"] == "sent" and rows[0]["recipients"] == ["ops@example.com"]


async def test_smtp_failure_is_retried_then_dead_lettered_and_logged_as_failed(db: Database) -> None:
    mailer, dead = FakeMailer(error=ConnectionRefusedError("smtp down")), FakeDead()

    assert (await processor(db, mailer, dead).process(command(GOOD))).status == "dead_lettered"

    rows = await deliveries(db)
    assert len(rows) == 1 and rows[0]["status"] == "failed" and "smtp down" in str(rows[0]["error"])
    assert dead.sent and dead.sent[0]["attempts"] == 2


@pytest.mark.parametrize(
    "payload",
    [
        {**GOOD, "to": []},
        {**GOOD, "to": ["not-an-address"]},
        {**GOOD, "to": ["a@example.com\r\nBcc: x@example.com"]},
        {**GOOD, "template": "nope"},
        {"template": "test_email"},
    ],
)
async def test_invalid_commands_are_dead_lettered_immediately(
    db: Database, payload: dict[str, object]
) -> None:
    mailer, dead = FakeMailer(), FakeDead()
    outcome = await processor(db, mailer, dead).process(command(payload))
    assert outcome.status == "dead_lettered" and mailer.sent == []
    assert dead.sent[0]["attempts"] == 1  # no pointless retries


def test_the_message_has_both_parts_and_rejects_header_injection() -> None:
    email = build_message(
        "no-reply@example.com", OutgoingEmail(["a@example.com"], "Hi", "text", "<p>html</p>")
    )
    assert email.is_multipart() and email["To"] == "a@example.com"
    with pytest.raises(ValueError, match="[Hh]eader"):
        build_message(
            "no-reply@example.com", OutgoingEmail(["a@example.com"], "Hi\r\nBcc: x@example.com", "t")
        )
