"""Alembic environment helper shared by all services.

Migrations run as the service's *owner* role (DDL on its own schema only), with credentials from OpenBao.
Each service keeps its Alembic history in its own schema (``<schema>.alembic_version``).

A service's ``migrations/env.py`` is just::

    from alembic import context
    from wms_common.migrate import run_env
    from wms_platform.settings import Settings
    run_env(context, Settings())
"""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy import create_engine, pool
from sqlalchemy.engine import URL

from .db import owner_url
from .openbao import OpenBaoClient, read_approle_files
from .settings import ServiceSettings


def migration_url(settings: ServiceSettings) -> URL | str:
    if settings.database_url:
        return settings.database_url

    async def fetch() -> URL:
        role_id, secret_id = read_approle_files(settings.approle_dir)
        client = OpenBaoClient(settings.openbao_addr, role_id, secret_id)
        try:
            await client.login_with_retry(settings.openbao_startup_timeout_s)
            return owner_url(await client.db_credentials(settings.wms_env, settings.service))
        finally:
            await client.aclose()

    return asyncio.run(fetch())


def run_env(context: Any, settings: ServiceSettings, target_metadata: Any = None) -> None:
    if context.is_offline_mode():
        raise RuntimeError("offline migrations are not supported (credentials come from OpenBao)")

    engine = create_engine(migration_url(settings), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table_schema=settings.service,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
