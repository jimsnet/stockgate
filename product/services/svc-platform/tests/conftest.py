"""Fixtures. Integration tests need a reachable Postgres superuser URL in ``TEST_DATABASE_URL``
(the Compose ``tools`` service sets it); without one they are skipped.

Each test session creates a throw-away database, runs the real Alembic migrations in it, and drops it.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url

SERVICE_ROOT = Path(__file__).resolve().parents[1]


def _conninfo(url: str, database: str | None = None) -> str:
    parsed = make_url(url).set(drivername="postgresql")
    if database:
        parsed = parsed.set(database=database)
    return parsed.render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    admin_url = os.environ.get("TEST_DATABASE_URL")
    if not admin_url:
        pytest.skip("TEST_DATABASE_URL not set")
    name = f"wms_test_{uuid.uuid4().hex[:10]}"
    try:
        admin = psycopg.connect(_conninfo(admin_url), autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as exc:
        pytest.skip(f"Postgres not reachable: {exc}")
    admin.execute(f'CREATE DATABASE "{name}"')  # noqa: S608 (name is generated above)
    url = make_url(admin_url).set(database=name).render_as_string(hide_password=False)
    try:
        with psycopg.connect(_conninfo(admin_url, name), autocommit=True) as conn:
            conn.execute("CREATE EXTENSION citext")
            conn.execute("CREATE SCHEMA platform")
        # The migrations need the worker role the outbox grants refer to
        admin.execute(
            "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wms_worker_app') "
            "THEN CREATE ROLE wms_worker_app NOLOGIN; END IF; END $$"
        )
        os.environ["DATABASE_URL"] = url  # read by migrations/env.py via Settings
        cfg = Config(str(SERVICE_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(SERVICE_ROOT / "migrations"))
        command.upgrade(cfg, "head")
        yield url
    finally:
        os.environ.pop("DATABASE_URL", None)
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')  # noqa: S608
        admin.close()


@pytest.fixture
def clean_db(pg_url: str) -> str:
    """The migrated database with all platform data removed."""
    with psycopg.connect(_conninfo(pg_url), autocommit=True) as conn:
        conn.execute("TRUNCATE platform.tenant_hosts, platform.tenant_branding, platform.tenants CASCADE")
    return pg_url
