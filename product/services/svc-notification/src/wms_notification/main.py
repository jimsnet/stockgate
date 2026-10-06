"""ASGI entrypoint: ``uvicorn wms_notification.main:create --factory``."""

from __future__ import annotations

import asyncio
import contextlib

from fastapi import FastAPI
from wms_common.app import create_app
from wms_common.consumer import ConsumerRunner, EventProcessor
from wms_common.context import AppContext
from wms_common.kafka import KafkaPublisher, KafkaSource, Publisher, Source

from . import __version__
from .handlers import make_handlers, record_failure
from .mail import Mailer, SmtpMailer, load_smtp_config
from .routes import router
from .settings import COMMANDS_TOPIC, Settings


def create(
    settings: Settings | None = None,
    *,
    mailer: Mailer | None = None,
    source: Source | None = None,
    dead_letter: Publisher | None = None,
) -> FastAPI:
    """Collaborators are injectable so tests run the real consumer without Kafka or an SMTP server."""
    settings = settings or Settings()
    running: dict[str, object] = {}

    async def on_startup(ctx: AppContext) -> None:
        if not settings.consumer_enabled:
            return
        assert ctx.db is not None
        the_mailer = mailer
        if the_mailer is None:
            assert ctx.openbao is not None, "SMTP settings come from OpenBao"
            config = await load_smtp_config(ctx.openbao, settings.wms_env)
            the_mailer = SmtpMailer(config, timeout_s=settings.mail_timeout_s)
        the_dead = dead_letter or KafkaPublisher(
            settings.kafka_bootstrap_servers, client_id="svc-notification"
        )
        the_source = source or KafkaSource(
            settings.kafka_bootstrap_servers,
            topics=[COMMANDS_TOPIC],
            group_id=COMMANDS_TOPIC,  # naming: wms.<service>.<purpose>
            client_id="svc-notification",
        )
        await the_dead.start()
        await the_source.start()
        processor = EventProcessor(
            ctx.db,
            consumer="notification",
            handlers=make_handlers(the_mailer),
            dead_letter=the_dead,
            on_dead_letter=record_failure,
            max_attempts=settings.consumer_max_attempts,
        )
        runner = ConsumerRunner(the_source, processor)
        ctx.health.add("consumer", runner.probe)
        running.update(runner=runner, source=the_source, dead=the_dead)
        running["task"] = asyncio.create_task(runner.run(), name="notification-consumer")

    async def on_shutdown(_ctx: AppContext) -> None:
        runner = running.get("runner")
        task = running.get("task")
        if isinstance(runner, ConsumerRunner):
            runner.stop()
        if isinstance(task, asyncio.Task):
            try:
                await asyncio.wait_for(task, 10)
            except TimeoutError:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        for name in ("source", "dead"):
            part = running.get(name)
            if part is not None:
                await part.stop()  # type: ignore[attr-defined]

    return create_app(
        settings,
        title="Notification service",
        version=__version__,
        routers=[router],
        on_startup=on_startup,
        on_shutdown=on_shutdown,
    )
