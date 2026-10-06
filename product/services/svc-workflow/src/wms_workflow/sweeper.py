"""Periodic housekeeping inside the service: gives back reservations whose hold ran out.

Each round works in its own transaction and locks the rows it takes (``SKIP LOCKED``), so several
instances may run it at the same time without doing anything twice.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field

from wms_common.context import AppContext
from wms_common.db import Database

from .issues import expire_due

log = logging.getLogger(__name__)


@dataclass
class Sweeper:
    interval_s: float = 60.0
    _task: asyncio.Task[None] | None = None
    _stop: asyncio.Event = field(default_factory=asyncio.Event)
    _last_ok: float = 0.0

    async def run_once(self, db: Database) -> int:
        async with db.session() as session:
            count = await expire_due(session)
        self._last_ok = time.monotonic()
        if count:
            log.info("reservation holds expired", extra={"issues": count})
        return count

    async def _loop(self, db: Database) -> None:
        while not self._stop.is_set():
            try:
                await self.run_once(db)
            except Exception:  # keep sweeping; the health probe reports a stuck sweeper
                log.exception("reservation expiry sweep failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), self.interval_s)

    async def probe(self) -> None:
        if self._last_ok and time.monotonic() - self._last_ok > max(3 * self.interval_s, 30):
            raise RuntimeError("the reservation expiry sweep has not completed recently")

    def start(self, ctx: AppContext) -> None:
        assert ctx.db is not None
        ctx.health.add("reservation-expiry", self.probe, required=False)
        self._task = asyncio.create_task(self._loop(ctx.db), name="reservation-expiry")

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
