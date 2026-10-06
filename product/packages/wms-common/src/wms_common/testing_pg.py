"""Integration-test support: a throw-away PostgreSQL database with a service's real migrations applied.

Needs ``TEST_DATABASE_URL`` (a superuser URL, e.g. ``postgresql+psycopg://user:pw@postgres:5432/postgres``).
Without it, or when the server is unreachable, callers get a pytest skip, so unit runs stay self-contained.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url


def conninfo(url: str, database: str | None = None) -> str:
    """libpq connection string for a SQLAlchemy URL (optionally against another database)."""
    parsed = make_url(url).set(drivername="postgresql")
    if database:
        parsed = parsed.set(database=database)
    return parsed.render_as_string(hide_password=False)


@contextmanager
def migrated_database(service_root: Path, schema: str) -> Iterator[str]:
    """Create a database + the service schema, run Alembic ``upgrade head``, yield its SQLAlchemy URL."""
    admin_url = os.environ.get("TEST_DATABASE_URL")
    if not admin_url:
        pytest.skip("TEST_DATABASE_URL not set")
    try:
        admin = psycopg.connect(conninfo(admin_url), autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as exc:
        pytest.skip(f"Postgres not reachable: {exc}")

    name = f"wms_test_{schema}_{uuid.uuid4().hex[:8]}"
    admin.execute(f'CREATE DATABASE "{name}"')  # noqa: S608 (identifier generated above)
    url = make_url(admin_url).set(database=name).render_as_string(hide_password=False)
    try:
        with psycopg.connect(conninfo(admin_url, name), autocommit=True) as conn:
            conn.execute("CREATE EXTENSION citext")
            conn.execute(f'CREATE SCHEMA "{schema}"')  # noqa: S608
        # Production roles carry `search_path = <schema>, public` (db-roles job); mirror it for the superuser
        admin.execute(f'ALTER DATABASE "{name}" SET search_path = "{schema}", public')  # noqa: S608
        # Outbox migrations grant to the worker role; roles are cluster-wide
        admin.execute(
            "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wms_worker_app') "
            "THEN CREATE ROLE wms_worker_app NOLOGIN; END IF; END $$"
        )
        os.environ["DATABASE_URL"] = url  # read by migrations/env.py through the service Settings
        cfg = Config(str(service_root / "alembic.ini"))
        cfg.set_main_option("script_location", str(service_root / "migrations"))
        command.upgrade(cfg, "head")
        yield url
    finally:
        os.environ.pop("DATABASE_URL", None)
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')  # noqa: S608
        admin.close()


def truncate(url: str, tables: list[str]) -> None:
    with psycopg.connect(conninfo(url), autocommit=True) as conn:
        conn.execute(f"TRUNCATE {', '.join(tables)} CASCADE")  # noqa: S608 (caller-supplied constants)


class _SqlRunner:
    """Quacks like ``alembic.op`` for the one method the outbox DDL helpers use."""

    def __init__(self, conn: psycopg.Connection[tuple[object, ...]]) -> None:
        self._conn = conn

    def execute(self, sql: str) -> None:
        self._conn.execute(sql)


@contextmanager
def outbox_database(schemas: list[str], *, inbox: bool = False) -> Iterator[str]:
    """A throw-away database with an empty ``outbox`` table in each of ``schemas`` (for the relay worker).

    With `inbox=True` each schema also gets an `inbox` table and the database `search_path` starts
    at the first schema, so unqualified SQL (as a consuming service writes it) works for a superuser.
    """
    from .consumer import create_inbox_table
    from .outbox import WORKER_APP_ROLE, create_outbox_table

    admin_url = os.environ.get("TEST_DATABASE_URL")
    if not admin_url:
        pytest.skip("TEST_DATABASE_URL not set")
    try:
        admin = psycopg.connect(conninfo(admin_url), autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as exc:
        pytest.skip(f"Postgres not reachable: {exc}")

    name = f"wms_test_outbox_{uuid.uuid4().hex[:8]}"
    admin.execute(f'CREATE DATABASE "{name}"')  # noqa: S608
    url = make_url(admin_url).set(database=name).render_as_string(hide_password=False)
    try:
        admin.execute(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{WORKER_APP_ROLE}') "  # noqa: S608
            f"THEN CREATE ROLE {WORKER_APP_ROLE} NOLOGIN; END IF; END $$"
        )
        with psycopg.connect(conninfo(admin_url, name), autocommit=True) as conn:
            for schema in schemas:
                conn.execute(f'CREATE SCHEMA "{schema}"')  # noqa: S608
                create_outbox_table(_SqlRunner(conn), schema)
                if inbox:
                    create_inbox_table(_SqlRunner(conn), schema)
        if inbox:
            admin.execute(f'ALTER DATABASE "{name}" SET search_path = "{schemas[0]}", public')  # noqa: S608
        yield url
    finally:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')  # noqa: S608
        admin.close()
