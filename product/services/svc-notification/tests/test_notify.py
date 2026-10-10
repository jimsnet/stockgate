"""``notification.notify``: the audience is resolved from the user directory, one mail per person."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import text
from wms_common.consumer import EventProcessor
from wms_common.db import Database
from wms_common.kafka import Message
from wms_common.scopes import FacilityScopes
from wms_common.testing import TENANT

from wms_notification.directory import KeycloakConfig, KeycloakDirectory, Person, StaticDirectory
from wms_notification.handlers import NOTIFY, make_handlers, record_failure
from wms_notification.templates import render

from .test_handlers import FakeDead, FakeMailer, no_sleep


def person(user_id: str, roles: set[str], scopes: list[str], locale: str | None = None) -> Person:
    return Person(
        user_id=user_id,
        email=f"{user_id}@example.com",
        name=user_id.title(),
        locale=locale,
        scopes=FacilityScopes(scopes),
        roles=frozenset(roles),
    )


PEOPLE = [
    person("sup", {"supervisor"}, ["*"], "hi"),
    person("admin", {"tenant_admin"}, ["*"]),
    person("north", {"supervisor"}, ["north.*"]),
    person("author", {"supervisor", "operator"}, ["*"]),
    person("qc", {"quality_inspector"}, ["south"], "ar"),
]
DIRECTORY = StaticDirectory({UUID(TENANT): PEOPLE})


@pytest.fixture
async def db(pg_url: str) -> AsyncIterator[Database]:
    database = Database(pg_url)
    async with database.session() as session:
        await session.execute(text("TRUNCATE notification.inbox, notification.deliveries"))
    yield database
    await database.dispose()


def command(payload: dict[str, object]) -> Message:
    envelope = {
        "event_id": str(uuid.uuid4()),
        "event_type": NOTIFY,
        "occurred_at": "2026-10-10T00:00:00+00:00",
        "tenant_id": TENANT,
        "actor": "author",
        "schema_version": 1,
        "payload": payload,
    }
    return Message("wms.notification.commands", b"k", json.dumps(envelope).encode(), {})


def processor(db: Database, mailer: FakeMailer, directory: Any = DIRECTORY) -> EventProcessor:
    return EventProcessor(
        db,
        consumer="notification",
        handlers=make_handlers(mailer, directory, product="Stockgate", public_url="https://wms.example.com/"),
        dead_letter=FakeDead(),
        on_dead_letter=record_failure,
        max_attempts=2,
        sleep=no_sleep,
    )


async def deliveries(db: Database) -> list[dict[str, object]]:
    async with db.session() as session:
        result = await session.execute(
            text("SELECT template, status, recipients FROM notification.deliveries")
        )
        return [dict(r) for r in result.mappings()]


APPROVAL = {
    "template": "approval_needed",
    "audience": {
        "roles": ["supervisor", "tenant_admin"],
        "facility_paths": ["south.wh1"],
        "exclude": ["author"],
    },
    "params": {
        "document_type": "stock_issue",
        "number": "IS-000012",
        "facility": "WH1 Main warehouse",
        "author": "Demo Operator",
        "path": "/app/consumption/abc",
    },
}


async def test_approvers_who_see_the_facility_get_one_mail_each_in_their_language(db: Database) -> None:
    mailer = FakeMailer()
    assert (await processor(db, mailer).process(command(APPROVAL))).status == "handled"
    by_address = {m.to[0]: m for m in mailer.sent}
    # north cannot see south.wh1; the author is excluded; the inspector lacks the role
    assert set(by_address) == {"sup@example.com", "admin@example.com"}
    assert "IS-000012" in by_address["admin@example.com"].subject
    assert "https://wms.example.com/app/consumption/abc" in by_address["admin@example.com"].text
    assert "स्टॉक निर्गम" in by_address["sup@example.com"].subject
    rows = await deliveries(db)
    assert rows[0]["status"] == "sent" and sorted(rows[0]["recipients"]) == [  # type: ignore[call-overload]
        "admin@example.com",
        "sup@example.com",
    ]


async def test_named_users_still_need_to_see_the_facility(db: Database) -> None:
    mailer = FakeMailer()
    payload = {
        "template": "outcome_rejected",
        "audience": {"users": ["north", "qc"], "facility_paths": ["south"]},
        "params": {"document_type": "stock_correction", "number": "SC-000003", "actor": "Sup", "note": ""},
    }
    assert (await processor(db, mailer).process(command(payload))).status == "handled"
    assert [m.to for m in mailer.sent] == [["qc@example.com"]]
    assert 'dir="rtl"' in (mailer.sent[0].html or "")


async def test_nobody_to_mail_is_logged_as_skipped(db: Database) -> None:
    mailer = FakeMailer()
    audience = {"roles": ["quality_inspector"], "facility_paths": ["east"], "exclude": []}
    payload = {**APPROVAL, "audience": audience}
    assert (await processor(db, mailer).process(command(payload))).status == "handled"
    assert mailer.sent == []
    assert (await deliveries(db))[0]["status"] == "skipped"


@pytest.mark.parametrize(
    "payload",
    [
        {**APPROVAL, "template": "nope"},
        {**APPROVAL, "audience": {"facility_paths": ["south"]}},
        {**APPROVAL, "audience": {"roles": ["Bad Role"]}},
    ],
)
async def test_invalid_notify_commands_are_dead_lettered(db: Database, payload: dict[str, object]) -> None:
    mailer = FakeMailer()
    assert (await processor(db, mailer).process(command(payload))).status == "dead_lettered"
    assert mailer.sent == []


async def test_without_a_directory_the_command_fails_and_is_logged(db: Database) -> None:
    assert (await processor(db, FakeMailer(), None).process(command(APPROVAL))).status == "dead_lettered"
    assert (await deliveries(db))[0]["status"] == "failed"


def test_an_empty_note_leaves_out_its_paragraph_and_links_are_clickable() -> None:
    params = {
        "document_type": "stock_correction",
        "number": "SC-1",
        "actor": "A",
        "facility": "F",
        "link": "https://x.example/app/corrections/1",
    }
    without = render("outcome_rejected", "en", {**params, "note": ""})
    assert "Note" not in without.text
    assert '<a href="https://x.example/app/corrections/1">' in without.html
    assert "Note: counted twice" in render("outcome_rejected", "en", {**params, "note": "counted twice"}).text


@pytest.mark.parametrize(
    "template",
    [
        "approval_needed",
        "qc_waiting",
        "outcome_approved",
        "outcome_rejected",
        "outcome_cancelled",
        "qc_failed",
    ],
)
@pytest.mark.parametrize("locale", ["en", "hi", "ar"])
def test_every_notify_template_renders_in_every_language(template: str, locale: str) -> None:
    rendered = render(template, locale, {"product": "P", "number": "N-1", "document_type": "transfer"})
    assert rendered.subject.startswith("P:") and "N-1" in rendered.subject + rendered.text


async def test_the_keycloak_directory_reads_tenant_users_with_their_effective_roles() -> None:
    seen: list[httpx.Request] = []
    other = str(uuid.uuid4())

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if path.endswith("/protocol/openid-connect/token"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
        if path.endswith("/admin/realms/wms/users"):
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "u1",
                        "enabled": True,
                        "email": "a@example.com",
                        "firstName": "Asha",
                        "lastName": "Rao",
                        "attributes": {
                            "tenant_id": [TENANT],
                            "facility_scopes": ["north.*"],
                            "locale": ["hi"],
                        },
                    },
                    {
                        "id": "u2",
                        "enabled": False,
                        "email": "b@example.com",
                        "attributes": {"tenant_id": [TENANT]},
                    },
                    {"id": "u3", "enabled": True, "attributes": {"tenant_id": [TENANT]}},
                    {
                        "id": "u4",
                        "enabled": True,
                        "email": "d@example.com",
                        "attributes": {"tenant_id": [other]},
                    },
                ],
            )
        if path.endswith("/users/u1/role-mappings/realm/composite"):
            return httpx.Response(200, json=[{"name": "supervisor"}, {"name": "default-roles-wms"}])
        return httpx.Response(404)

    directory = KeycloakDirectory(
        KeycloakConfig("http://kc/auth", "wms", "wms-notification", "s3cret"),
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    [found] = await directory.people(UUID(TENANT))
    assert found.user_id == "u1" and found.name == "Asha Rao" and found.locale == "hi"
    assert "supervisor" in found.roles and found.scopes.allows("north.wh1")
    listing = next(r for r in seen if r.url.path.endswith("/users"))
    assert listing.url.params["q"] == f"tenant_id:{TENANT}"
    assert listing.headers["authorization"] == "Bearer tok"
    calls = len(seen)
    await directory.people(UUID(TENANT))
    assert len(seen) == calls  # cached
    assert "s3cret" not in repr(directory._config)
