"""Async SQLAlchemy engine/session management.

Runtime uses the service's *app* role (DML only). Migrations use the *owner* role (see ``migrate.py``).
Each role's ``search_path`` is ``<own schema>, public`` (``public`` only holds the citext/pgcrypto
extensions). A role cannot read other services' schemas because it has no privileges on them.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from .openbao import DbCredentials, OpenBaoClient
from .settings import ServiceSettings

DRIVER = "postgresql+psycopg"


def build_url(username: str, password: str, host: str, port: int, database: str) -> URL:
    # URL.create escapes the password; never format credentials into a string by hand.
    return URL.create(DRIVER, username=username, password=password, host=host, port=port, database=database)


def app_url(creds: DbCredentials) -> URL:
    return build_url(creds.app_username, creds.app_password, creds.host, creds.port, creds.database)


def owner_url(creds: DbCredentials) -> URL:
    return build_url(creds.owner_username, creds.owner_password, creds.host, creds.port, creds.database)


class Database:
    def __init__(self, url: URL | str, *, pool_size: int = 10, echo: bool = False) -> None:
        self.engine: AsyncEngine = create_async_engine(
            url, pool_size=pool_size, max_overflow=5, pool_pre_ping=True, echo=echo
        )
        self._sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """A session that commits on success and rolls back on error (one transaction per use)."""
        async with self._sessions() as session, session.begin():
            yield session

    async def ping(self) -> None:
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def dispose(self) -> None:
        await self.engine.dispose()


async def database_for_runtime(settings: ServiceSettings, openbao: OpenBaoClient | None) -> Database:
    if settings.database_url:
        return Database(settings.database_url)
    if openbao is None:
        raise RuntimeError("OpenBao client required when DATABASE_URL is not set")
    creds = await openbao.db_credentials(settings.wms_env, settings.service)
    return Database(app_url(creds))
