"""Helpers for one-shot jobs (seeding, maintenance) that run outside the web server.

A job connects exactly like the service: its own AppRole, its own database credentials from OpenBao.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from .db import Database, database_for_runtime
from .log import configure_logging
from .openbao import OpenBaoClient, read_approle_files
from .settings import ServiceSettings


@asynccontextmanager
async def job_database(settings: ServiceSettings) -> AsyncIterator[Database]:
    configure_logging(settings.log_level, f"{settings.service_name}-job", settings.wms_env)
    openbao: OpenBaoClient | None = None
    if not settings.database_url:
        role_id, secret_id = read_approle_files(settings.approle_dir)
        openbao = OpenBaoClient(settings.openbao_addr, role_id, secret_id)
        await openbao.login_with_retry(settings.openbao_startup_timeout_s)
    db = await database_for_runtime(settings, openbao)
    try:
        yield db
    finally:
        await db.dispose()
        if openbao:
            await openbao.aclose()
