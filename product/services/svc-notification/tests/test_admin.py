"""Admin endpoints (real database) and the consumer wired into the running app (fake Kafka and SMTP)."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx
import pytest
from sqlalchemy import text
from wms_common.db import Database
from wms_common.kafka import Message
from wms_common.testing import TENANT, Keys, install_test_context, make_settings

from wms_notification.handlers import SEND_EMAIL
from wms_notification.main import create
from wms_notification.settings import Settings

from .test_handlers import FakeDead, FakeMailer

OTHER_TENANT = "00000000-0000-4000-8000-0000000000ff"


@pytest.fixture
def keys() -> Keys:
    return Keys()


@pytest.fixture
async def db(pg_url: str) -> AsyncIterator[Database]:
    database = Database(pg_url)
    async with database.session() as session:
        await session.execute(
            text("TRUNCATE notification.outbox, notification.inbox, notification.deliveries")
        )
    yield database
    await database.dispose()


@pytest.fixture
async def client(db: Database, keys: Keys) -> AsyncIterator[httpx.AsyncClient]:
    settings = make_settings(Settings, consumer_enabled=False, product_name="Stockgate")
    assert isinstance(settings, Settings)
    app = create(settings)
    http = install_test_context(app, settings, keys, db=db)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c
    await http.aclose()


def bearer(keys: Keys, **claims: object) -> dict[str, str]:
    return {"Authorization": f"Bearer {keys.token(**claims)}"}


async def test_an_admin_queues_a_test_email_through_the_outbox(
    client: httpx.AsyncClient, keys: Keys, db: Database
) -> None:
    response = await client.post(
        "/api/notification/v1/test-email",
        json={"to": "ops@example.com", "locale": "hi"},
        headers=bearer(keys, roles=["tenant_admin"]),
    )
    assert response.status_code == 202
    async with db.session() as session:
        row = (
            (
                await session.execute(
                    text("SELECT topic, event_type, payload, published_at FROM notification.outbox")
                )
            )
            .mappings()
            .one()
        )
    assert row["topic"] == "wms.notification.commands" and row["event_type"] == SEND_EMAIL
    assert row["published_at"] is None
    command = row["payload"]["payload"]
    assert command == {
        "to": ["ops@example.com"],
        "template": "test_email",
        "locale": "hi",
        "params": {"product": "Stockgate"},
    }
    assert row["payload"]["tenant_id"] == TENANT and row["payload"]["event_id"] == response.json()["event_id"]


async def test_other_roles_cannot_send_or_read(client: httpx.AsyncClient, keys: Keys) -> None:
    for roles in (["operator"], ["viewer"], ["supervisor"]):
        post = await client.post(
            "/api/notification/v1/test-email", json={"to": "a@example.com"}, headers=bearer(keys, roles=roles)
        )
        assert post.status_code == 403
        assert (
            await client.get("/api/notification/v1/deliveries", headers=bearer(keys, roles=roles))
        ).status_code == 403
    assert (await client.get("/api/notification/v1/deliveries")).status_code == 401


async def test_bad_addresses_are_refused(client: httpx.AsyncClient, keys: Keys) -> None:
    for bad in ("nope", "a@b.com, c@d.com", "a@b.com\r\nBcc: x@y.com"):
        response = await client.post(
            "/api/notification/v1/test-email", json={"to": bad}, headers=bearer(keys, roles=["tenant_admin"])
        )
        assert response.status_code == 422


async def test_deliveries_are_scoped_to_the_callers_tenant(
    client: httpx.AsyncClient, keys: Keys, db: Database
) -> None:
    async with db.session() as session:
        for tenant, subject in ((TENANT, "mine"), (OTHER_TENANT, "theirs")):
            await session.execute(
                text(
                    "INSERT INTO notification.deliveries (id, tenant_id, event_id, template, recipients, subject, status) "
                    "VALUES (:id, :t, :e, 'test_email', '[\"a@example.com\"]', :s, 'sent')"
                ),
                {"id": uuid.uuid4(), "t": tenant, "e": uuid.uuid4(), "s": subject},
            )
    response = await client.get(
        "/api/notification/v1/deliveries", headers=bearer(keys, roles=["tenant_admin"])
    )
    assert response.status_code == 200
    assert [d["subject"] for d in response.json()] == ["mine"]


@dataclass
class QueueSource:
    queue: deque[Message] = field(default_factory=deque)
    commits: int = 0

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def next(self, timeout_s: float) -> Message | None:
        if self.queue:
            return self.queue.popleft()
        await asyncio.sleep(0.01)
        return None

    async def commit(self) -> None:
        self.commits += 1


async def test_the_running_app_consumes_a_command_and_sends_the_mail(db: Database, pg_url: str) -> None:
    envelope = {
        "event_id": str(uuid.uuid4()),
        "event_type": SEND_EMAIL,
        "occurred_at": "2026-10-06T00:00:00+00:00",
        "tenant_id": TENANT,
        "actor": "user-1",
        "schema_version": 1,
        "payload": {
            "to": ["ops@example.com"],
            "template": "test_email",
            "locale": "en",
            "params": {"product": "P"},
        },
    }
    source = QueueSource(
        deque([Message("wms.notification.commands", b"k", json.dumps(envelope).encode(), {})])
    )
    mailer = FakeMailer()
    settings = make_settings(Settings, database_url=pg_url)
    assert isinstance(settings, Settings)
    app = create(settings, mailer=mailer, source=source, dead_letter=FakeDead())

    async with app.router.lifespan_context(app):
        for _ in range(100):
            if source.commits:
                break
            await asyncio.sleep(0.05)
        assert source.commits == 1 and len(mailer.sent) == 1
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            ready = await client.get("/readyz")
            assert ready.status_code == 200 and ready.json()["checks"]["consumer"] == "ok"
