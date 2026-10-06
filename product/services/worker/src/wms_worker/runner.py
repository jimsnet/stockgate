"""The relay loop and its health."""

from __future__ import annotations

import asyncio
import logging
import time

from wms_common.db import Database
from wms_common.kafka import Publisher

from .relay import pending_stats, purge_published, relay_schema
from .settings import Settings

logger = logging.getLogger(__name__)


class RelayRunner:
    def __init__(self, db: Database, publisher: Publisher, settings: Settings) -> None:
        self._db = db
        self._publisher = publisher
        self._settings = settings
        self._stop = asyncio.Event()
        self._backoff_s = 0.0
        self._last_purge = 0.0
        self._last_cycle = time.monotonic()
        self._oldest_pending_s = 0.0
        self.published_total = 0
        self.dead_lettered_total = 0
        self.last_error: str | None = None

    # ---- one pass over every schema --------------------------------------------------------------
    async def cycle(self) -> int:
        """Relay each schema once. Returns the number of events published (0 means idle)."""
        published = 0
        failed = False
        for schema in self._settings.relay_schemas:
            try:
                result = await relay_schema(self._db, self._publisher, schema, self._settings)
            except Exception:  # noqa: BLE001 - one schema's trouble must not stop the others
                logger.exception("relay failed", extra={"schema": schema})
                self.last_error = f"{schema}: database error"
                failed = True
                continue
            published += result.published
            self.published_total += result.published
            self.dead_lettered_total += result.dead_lettered
            if result.error:
                self.last_error = f"{schema}: {result.error}"
                logger.warning("relay stopped early", extra={"schema": schema, "error": result.error})
                failed = True
            if result.published:
                logger.info("relayed", extra={"schema": schema, "count": result.published})
        if failed:
            self._backoff_s = min(max(self._backoff_s * 2, 1.0), self._settings.relay_max_backoff_s)
        else:
            self._backoff_s = 0.0
            self.last_error = None
        self._last_cycle = time.monotonic()
        return published

    async def housekeeping(self) -> None:
        """Purge old published rows and refresh the lag figure (runs on its own, slower, schedule)."""
        oldest = 0.0
        for schema in self._settings.relay_schemas:
            try:
                deleted = await purge_published(self._db, schema, self._settings.purge_after_days)
                stats = await pending_stats(self._db, schema)
            except Exception:  # noqa: BLE001
                logger.exception("housekeeping failed", extra={"schema": schema})
                continue
            oldest = max(oldest, stats.oldest_age_s)
            if deleted or stats.count:
                logger.info(
                    "outbox status",
                    extra={
                        "schema": schema,
                        "purged": deleted,
                        "pending": stats.count,
                        "oldest_pending_s": round(stats.oldest_age_s, 1),
                    },
                )
        self._oldest_pending_s = oldest

    # ---- lifecycle -------------------------------------------------------------------------------
    async def run(self) -> None:
        while not self._stop.is_set():
            published = await self.cycle()
            if time.monotonic() - self._last_purge >= self._settings.purge_interval_s:
                self._last_purge = time.monotonic()
                await self.housekeeping()
            # A full batch means there is probably more waiting: go again immediately.
            busy = published >= self._settings.relay_batch_size
            delay = self._backoff_s or (0.0 if busy else self._settings.relay_poll_interval_s)
            if delay:
                try:
                    await asyncio.wait_for(self._stop.wait(), delay)
                except TimeoutError:
                    pass

    def stop(self) -> None:
        self._stop.set()

    # ---- health ----------------------------------------------------------------------------------
    async def probe(self) -> None:
        """Readiness: the loop is alive, Kafka is accepting messages, and nothing has been stuck for long."""
        if time.monotonic() - self._last_cycle > self._settings.ready_max_idle_s:
            raise RuntimeError("relay loop is not cycling")
        if self.last_error:
            raise RuntimeError(f"relay error: {self.last_error}")
        if self._oldest_pending_s > self._settings.ready_max_lag_s:
            raise RuntimeError("outbox lag too high")
