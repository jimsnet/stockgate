"""Periodic clean-up of branding images that no tenant references any more.

Uploads store the image first and then save its key, and a replaced image is deleted after the response;
either step can fail and leave an object behind. A round reads the referenced keys with ``FOR SHARE``
(uploads hold ``FOR UPDATE`` from before the object is written until they commit), then deletes listed
objects that are not referenced and are older than ``min_age_s``. Deletes are idempotent, so several
instances may sweep at once.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from wms_common.context import AppContext
from wms_common.db import Database

from .assets import AssetStore

log = logging.getLogger(__name__)

PREFIX = "tenants/"
_KEY_RE = re.compile(r"^tenants/[0-9a-f-]{36}/(logo|favicon)-[0-9a-f]{32}\.png$")


@dataclass
class AssetSweeper:
    assets: Callable[[], AssetStore | None]
    interval_s: float = 3600.0
    min_age_s: float = 600.0
    _task: asyncio.Task[None] | None = None
    _stop: asyncio.Event = field(default_factory=asyncio.Event)
    _last_ok: float = 0.0

    async def run_once(self, db: Database) -> int:
        assets = self.assets()
        if assets is None:
            self._last_ok = time.monotonic()
            return 0
        removed = 0
        async with db.session() as session:
            rows = await session.execute(
                text("SELECT logo_object_key, favicon_object_key FROM platform.tenant_branding FOR SHARE")
            )
            referenced = {key for row in rows for key in row if key}
            cutoff = datetime.now(UTC) - timedelta(seconds=self.min_age_s)
            for listed in await assets.store.list_objects(assets.bucket, PREFIX):
                if listed.key in referenced or not _KEY_RE.match(listed.key) or listed.last_modified > cutoff:
                    continue
                await assets.store.delete(assets.bucket, listed.key)
                removed += 1
        self._last_ok = time.monotonic()
        if removed:
            log.info("unreferenced branding images removed", extra={"objects": removed})
        return removed

    async def _loop(self, db: Database) -> None:
        while not self._stop.is_set():
            try:
                await self.run_once(db)
            except Exception:  # keep sweeping; the health probe reports a stuck sweeper
                log.exception("branding image clean-up failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), self.interval_s)

    async def probe(self) -> None:
        if self._last_ok and time.monotonic() - self._last_ok > max(3 * self.interval_s, 30):
            raise RuntimeError("the branding image clean-up has not completed recently")

    def start(self, ctx: AppContext) -> None:
        assert ctx.db is not None
        ctx.health.add("branding-image-cleanup", self.probe, required=False)
        self._task = asyncio.create_task(self._loop(ctx.db), name="branding-image-cleanup")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
