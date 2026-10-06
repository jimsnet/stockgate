from __future__ import annotations

from sqlalchemy import text
from wms_common.db import Database

from wms_worker.publisher import PublishError
from wms_worker.relay import pending_stats, purge_published, relay_schema
from wms_worker.runner import RelayRunner
from wms_worker.settings import Settings

from .conftest import FakePublisher, add_event, row


async def test_events_are_published_in_order_with_headers_and_marked(
    db: Database, settings: Settings
) -> None:
    first = await add_event(db, "catalog", event_type="catalog.a", key="k1", age_s=3)
    second = await add_event(db, "catalog", event_type="catalog.b", key="k1", age_s=2)
    third = await add_event(db, "catalog", event_type="catalog.c", key="k2", age_s=1)
    publisher = FakePublisher()

    result = await relay_schema(db, publisher, "catalog", settings)

    assert result.published == 3 and result.error is None
    assert [s.value["event_type"] for s in publisher.sent] == ["catalog.a", "catalog.b", "catalog.c"]
    assert publisher.sent[0].topic == "wms.catalog.events"
    assert publisher.sent[0].key == "k1"
    assert publisher.sent[0].headers["event_id"] == str(first)
    assert publisher.sent[0].headers["schema_version"] == "1"
    for event_id in (first, second, third):
        assert (await row(db, "catalog", event_id))["published_at"] is not None

    again = await relay_schema(db, publisher, "catalog", settings)
    assert again.published == 0 and len(publisher.sent) == 3  # nothing is sent twice


async def test_broker_trouble_keeps_order_and_does_not_burn_attempts(
    db: Database, settings: Settings
) -> None:
    a = await add_event(db, "catalog", event_type="catalog.a", age_s=3)
    b = await add_event(db, "catalog", event_type="catalog.b", age_s=2)
    c = await add_event(db, "catalog", event_type="catalog.c", age_s=1)
    publisher = FakePublisher(fail={"catalog.b": PublishError("broker unavailable", permanent=False)})

    result = await relay_schema(db, publisher, "catalog", settings)

    assert result.published == 1 and result.error == "broker unavailable"
    assert (await row(db, "catalog", a))["published_at"] is not None
    stuck = await row(db, "catalog", b)
    assert (
        stuck["published_at"] is None
        and stuck["attempts"] == 0
        and stuck["last_error"] == "broker unavailable"
    )
    assert (await row(db, "catalog", c))["published_at"] is None  # c must not overtake b

    publisher.fail.clear()
    await relay_schema(db, publisher, "catalog", settings)
    assert [s.value["event_type"] for s in publisher.sent] == ["catalog.a", "catalog.b", "catalog.c"]


async def test_permanently_rejected_event_is_dead_lettered_after_max_attempts(
    db: Database, settings: Settings
) -> None:
    bad = await add_event(db, "catalog", event_type="catalog.bad", age_s=2)
    good = await add_event(db, "catalog", event_type="catalog.good", age_s=1)
    publisher = FakePublisher(fail={"catalog.bad": PublishError("message too large", permanent=True)})

    for expected_attempts in (1, 2):
        result = await relay_schema(db, publisher, "catalog", settings)
        assert result.published == 0 and result.dead_lettered == 0
        assert (await row(db, "catalog", bad))["attempts"] == expected_attempts
        assert (await row(db, "catalog", good))["published_at"] is None  # still waiting behind it

    result = await relay_schema(db, publisher, "catalog", settings)  # third attempt reaches the limit
    assert result.dead_lettered == 1
    assert (await row(db, "catalog", bad))["published_at"] is not None
    dead = [s for s in publisher.sent if s.topic == "wms.dead-letter"]
    assert len(dead) == 1
    assert dead[0].key == "wms.catalog.events"
    assert dead[0].value["error"] == "message too large"
    assert dead[0].value["source_schema"] == "catalog"
    assert dead[0].value["envelope"]["event_type"] == "catalog.bad"  # type: ignore[index]

    await relay_schema(db, publisher, "catalog", settings)  # the next event is no longer blocked
    assert (await row(db, "catalog", good))["published_at"] is not None


async def test_a_schema_without_an_outbox_yet_is_skipped(db: Database, settings: Settings) -> None:
    result = await relay_schema(db, FakePublisher(), "workflow", settings)
    assert result.missing and result.published == 0


async def test_only_one_relay_works_on_a_schema_at_a_time(db: Database, settings: Settings) -> None:
    await add_event(db, "catalog")
    publisher = FakePublisher()
    async with db.session() as holder:
        await holder.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('wms.outbox.catalog', 0))"))
        # The holder is a different connection, so the relay cannot take the lock and must back off.
        blocked = await relay_schema(db, publisher, "catalog", settings)
    assert blocked.busy and publisher.sent == []
    assert (await relay_schema(db, publisher, "catalog", settings)).published == 1


async def test_purge_removes_only_old_published_rows(db: Database) -> None:
    old = await add_event(db, "catalog", age_s=10 * 86400, published=True)
    fresh = await add_event(db, "catalog", age_s=60, published=True)
    waiting = await add_event(db, "catalog", age_s=10 * 86400)

    assert await purge_published(db, "catalog", 7) == 1

    async with db.session() as session:
        ids = {r[0] for r in (await session.execute(text('SELECT id FROM "catalog".outbox'))).all()}
    assert ids == {fresh, waiting} and old not in ids


async def test_pending_stats_report_count_and_age(db: Database) -> None:
    await add_event(db, "inventory", age_s=120)
    await add_event(db, "inventory", age_s=5)
    await add_event(db, "inventory", published=True)
    stats = await pending_stats(db, "inventory")
    assert stats.count == 2 and 119 <= stats.oldest_age_s <= 130


async def test_runner_cycles_all_schemas_and_reports_health(db: Database, settings: Settings) -> None:
    await add_event(db, "catalog", event_type="catalog.x")
    await add_event(db, "inventory", event_type="inventory.y")
    publisher = FakePublisher()
    runner = RelayRunner(db, publisher, settings)

    assert await runner.cycle() == 2
    await runner.probe()  # healthy

    publisher.fail["catalog.z"] = PublishError("broker unavailable", permanent=False)
    await add_event(db, "catalog", event_type="catalog.z")
    await runner.cycle()
    try:
        await runner.probe()
    except RuntimeError as exc:
        assert "broker unavailable" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("probe should fail while the broker rejects messages")

    publisher.fail.clear()
    await runner.cycle()
    await runner.probe()  # recovered
