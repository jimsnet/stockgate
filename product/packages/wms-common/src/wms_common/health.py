"""Liveness / readiness.

* ``/healthz``  process is up (no dependency checks; used by container liveness)
* ``/readyz``   required dependencies (e.g. database) are reachable; optional ones only degrade status
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse

Probe = Callable[[], Awaitable[None]]


@dataclass(frozen=True)
class ProbeSpec:
    name: str
    check: Probe
    required: bool = True


class HealthRegistry:
    def __init__(self) -> None:
        self._probes: list[ProbeSpec] = []

    def add(self, name: str, check: Probe, *, required: bool = True) -> None:
        self._probes.append(ProbeSpec(name, check, required))

    async def run(self, timeout_s: float = 2.0) -> tuple[bool, dict[str, str]]:
        results: dict[str, str] = {}
        ok = True

        async def one(spec: ProbeSpec) -> None:
            nonlocal ok
            try:
                await asyncio.wait_for(spec.check(), timeout_s)
                results[spec.name] = "ok"
            except Exception:  # noqa: BLE001 - any failure means "not ready"; details stay in logs
                results[spec.name] = "failed" if spec.required else "degraded"
                if spec.required:
                    ok = False

        await asyncio.gather(*(one(p) for p in self._probes))
        return ok, results


def health_router(registry: HealthRegistry) -> APIRouter:
    router = APIRouter(include_in_schema=False)

    @router.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @router.get("/readyz")
    async def readyz(response: Response) -> JSONResponse:
        ok, checks = await registry.run()
        return JSONResponse(
            {"status": "ok" if ok else "unavailable", "checks": checks}, status_code=200 if ok else 503
        )

    return router
