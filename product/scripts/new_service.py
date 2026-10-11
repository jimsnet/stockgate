#!/usr/bin/env python3
"""Scaffold a new Python API service so every service starts identical.

    python scripts/new_service.py catalog "Facilities, SKUs, units of measure, suppliers, departments."
    python scripts/new_service.py notification "E-mail and in-app notifications." --no-outbox

Creates ``services/svc-<name>/`` (pyproject, Alembic, FastAPI app on the shared factory, tests), adds the
Compose services (``migrate-<name>`` + ``svc-<name>``) and the gateway route. It never overwrites an
existing service. Afterwards generate the lock file and run the checks:

    scripts/check.ps1 services/svc-<name>     (after: poetry lock inside the tools container)

Standard library only, so it runs anywhere.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PRODUCT = Path(__file__).resolve().parents[1]
COMPOSE = PRODUCT / "infra" / "docker" / "docker-compose.yml"
GATEWAY = PRODUCT / "infra" / "gateway" / "dynamic" / "20-api.yml"
MARK_ANCHORS = "# <<x-services>>"
MARK_SERVICES = "  # <<services>>"
MARK_GATEWAY_ROUTERS = "    # <<routers>>"
MARK_GATEWAY_SERVICES = "    # <<services>>"

NAME_RE = re.compile(r"^[a-z][a-z0-9]{1,20}$")

PYPROJECT = '''[tool.poetry]
name = "svc-@@NAME@@"
version = "0.1.0"
description = "@@DESC@@"
authors = ["Flagestrator"]
packages = [{ include = "wms_@@NAME@@", from = "src" }]

[tool.poetry.dependencies]
python = "^3.12"
wms-common = { path = "../../packages/wms-common" }

[tool.poetry.group.dev.dependencies]
pytest = "^8.3"
pytest-asyncio = "^0.24"
ruff = ">=0.8"
mypy = "^1.13"

[build-system]
requires = ["poetry-core>=1.9"]
build-backend = "poetry.core.masonry.api"

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
pythonpath = ["src"]

[tool.ruff]
line-length = 110
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "I", "B", "UP", "S", "ASYNC"]
ignore = ["S101"]

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S105", "S106", "S108"]
"migrations/**" = ["S608"]

[tool.mypy]
python_version = "3.12"
strict = true
plugins = ["pydantic.mypy"]
'''

ALEMBIC_INI = """[alembic]
script_location = migrations
# Connection comes from OpenBao (see migrations/env.py); no URL is ever written here.
prepend_sys_path = src
path_separator = os

[loggers]
keys = root

[handlers]
keys = console

[formatters]
keys = generic

[logger_root]
level = WARN
handlers = console

[handler_console]
class = StreamHandler
args = (sys.stderr,)
formatter = generic

[formatter_generic]
format = %(levelname)-5.5s [%(name)s] %(message)s
"""

ENV_PY = """from alembic import context
from wms_common.migrate import run_env

from wms_@@NAME@@.settings import Settings

run_env(context, Settings())
"""

MAKO = '''"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}
"""

from alembic import op

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = None
depends_on = None


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
'''

MIGRATION_OUTBOX = '''"""baseline: transactional outbox

Revision ID: 0001
Revises:
Create Date: @@DATE@@
"""

from alembic import op
from wms_common.outbox import create_outbox_table, drop_outbox_table

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    create_outbox_table(op, "@@NAME@@")


def downgrade() -> None:
    drop_outbox_table(op, "@@NAME@@")
'''

MIGRATION_EMPTY = '''"""baseline (schema is created by the db-roles job; tables arrive in later revisions)

Revision ID: 0001
Revises:
Create Date: @@DATE@@
"""

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
'''

INIT_PY = '__version__ = "0.1.0"\n'

SETTINGS_PY = '''from __future__ import annotations

from wms_common.settings import ServiceSettings


class Settings(ServiceSettings):
    service: str = "@@NAME@@"
'''

ROUTES_PY = '''"""@@TITLE@@ API. Served under ``/api/@@NAME@@/v1`` (prefix added by the app factory)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel
from wms_common.context import CurrentPrincipal

from . import __version__

router = APIRouter(tags=["@@NAME@@"])


class InfoResponse(BaseModel):
    service: str
    version: str
    tenant_id: UUID


@router.get("/info", summary="Service identity and the caller's tenant (proves token verification works)")
async def get_info(principal: CurrentPrincipal) -> InfoResponse:
    return InfoResponse(service="@@NAME@@", version=__version__, tenant_id=principal.tenant_id)
'''

MAIN_PY = '''"""ASGI entrypoint: ``uvicorn wms_@@NAME@@.main:create --factory``."""

from __future__ import annotations

from fastapi import FastAPI
from wms_common.app import create_app

from . import __version__
from .routes import router
from .settings import Settings


def create(settings: Settings | None = None) -> FastAPI:
    return create_app(
        settings or Settings(),
        title="@@TITLE@@ service",
        version=__version__,
        routers=[router],
    )
'''

CONFTEST = '''"""Integration tests use a throw-away Postgres with the real migrations (wms_common.testing_pg)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from wms_common.testing_pg import migrated_database

SERVICE_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    with migrated_database(SERVICE_ROOT, "@@NAME@@") as url:
        yield url
'''

TEST_ROUTES = '''from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from wms_common.testing import TENANT, Keys, install_test_context, make_settings

from wms_@@NAME@@.main import create
from wms_@@NAME@@.settings import Settings


@pytest.fixture
def keys() -> Keys:
    return Keys()


@pytest.fixture
async def app(keys: Keys) -> AsyncIterator[FastAPI]:
    settings = make_settings(Settings)
    assert isinstance(settings, Settings)
    application = create(settings)
    http = install_test_context(application, settings, keys)
    yield application
    await http.aclose()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_info_reports_service_and_tenant(client: httpx.AsyncClient, keys: Keys) -> None:
    response = await client.get(
        "/api/@@NAME@@/v1/info", headers={"Authorization": f"Bearer {keys.token()}"}
    )
    assert response.status_code == 200
    assert response.json()["service"] == "@@NAME@@"
    assert response.json()["tenant_id"] == TENANT


async def test_info_requires_a_valid_token(client: httpx.AsyncClient, keys: Keys) -> None:
    assert (await client.get("/api/@@NAME@@/v1/info")).status_code == 401
    expired = keys.token(exp=1)
    response = await client.get("/api/@@NAME@@/v1/info", headers={"Authorization": f"Bearer {expired}"})
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")


async def test_token_without_tenant_is_rejected(client: httpx.AsyncClient, keys: Keys) -> None:
    response = await client.get(
        "/api/@@NAME@@/v1/info", headers={"Authorization": f"Bearer {keys.token(tenant_id=None)}"}
    )
    assert response.status_code == 403
    assert response.json()["code"] == "TENANT_CLAIM_MISSING"


async def test_openapi_is_published(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/@@NAME@@/v1/openapi.json")
    assert response.status_code == 200
    assert "/api/@@NAME@@/v1/info" in response.json()["paths"]
'''

TEST_DB_OUTBOX = '''from __future__ import annotations

from uuid import UUID

from sqlalchemy import text
from wms_common.db import Database
from wms_common.outbox import enqueue_event
from wms_common.testing import TENANT


async def test_migrations_applied(pg_url: str) -> None:
    db = Database(pg_url)
    async with db.session() as session:
        result = await session.execute(text("SELECT version_num FROM @@NAME@@.alembic_version"))
        version = result.scalar_one()
    await db.dispose()
    assert version


async def test_events_are_written_to_the_outbox_and_wait_for_the_relay(pg_url: str) -> None:
    db = Database(pg_url)
    async with db.session() as session:
        event_id = await enqueue_event(
            session,
            domain="@@NAME@@",
            tenant_id=UUID(TENANT),
            event_type="@@NAME@@.smoke_tested",
            aggregate_type="smoke",
            aggregate_id="agg-1",
            payload={"hello": "world"},
            actor="user-1",
        )
    async with db.session() as session:
        row = (
            await session.execute(
                text(
                    "SELECT topic, key, event_type, published_at, payload "
"FROM @@NAME@@.outbox WHERE id = :id"
                ),
                {"id": event_id},
            )
        ).mappings().one()
    await db.dispose()

    assert row["topic"] == "wms.@@NAME@@.events"
    assert row["key"] == "agg-1"
    assert row["published_at"] is None
    assert row["payload"]["tenant_id"] == TENANT
    assert row["payload"]["payload"] == {"hello": "world"}
    assert row["payload"]["event_type"] == "@@NAME@@.smoke_tested"
'''

TEST_DB_PLAIN = '''from __future__ import annotations

from sqlalchemy import text
from wms_common.db import Database


async def test_migrations_applied(pg_url: str) -> None:
    db = Database(pg_url)
    async with db.session() as session:
        result = await session.execute(text("SELECT version_num FROM @@NAME@@.alembic_version"))
        version = result.scalar_one()
    await db.dispose()
    assert version
'''

COMPOSE_ANCHORS = """x-svc-env-@@NAME@@: &svc-env-@@NAME@@
  <<: *svc-env
  SERVICE: @@NAME@@

x-py-build-@@NAME@@: &py-build-@@NAME@@
  image: wms/svc-@@NAME@@:${WMS_VERSION:-dev}
  build:
    context: ../..
    dockerfile: infra/docker/python-service.Dockerfile
    args:
      SERVICE_DIR: svc-@@NAME@@
      APP_MODULE: wms_@@NAME@@.main:create

x-approle-@@NAME@@: &approle-@@NAME@@
  - type: volume
    source: openbao-approle
    target: /approle
    read_only: true
    volume: { subpath: @@NAME@@ }

"""

COMPOSE_SERVICES = """  migrate-@@NAME@@:
    <<: *py-build-@@NAME@@
    command: ["alembic", "upgrade", "head"]
    environment: *svc-env-@@NAME@@
    depends_on: *svc-deps
    volumes: *approle-@@NAME@@
    restart: "no"
    networks: [backend]

  svc-@@NAME@@:
    <<: [*restart, *py-build-@@NAME@@]
    environment: *svc-env-@@NAME@@
    depends_on:
      <<: *svc-deps
      migrate-@@NAME@@:
        condition: service_completed_successfully
    volumes: *approle-@@NAME@@
    healthcheck: *svc-healthcheck
    networks: [backend]

"""

GATEWAY_ROUTER = """    api-@@NAME@@:
      rule: "PathPrefix(`/api/@@NAME@@/`)"
      entryPoints: [web]
      service: svc-@@NAME@@
"""

GATEWAY_SERVICE = """    svc-@@NAME@@:
      loadBalancer:
        servers:
          - url: "http://svc-@@NAME@@:8000"
"""


def render(template: str, **values: str) -> str:
    out = template
    for key, value in values.items():
        out = out.replace(f"@@{key}@@", value)
    return out


def write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def insert_before(path: Path, marker: str, block: str) -> None:
    text = path.read_text(encoding="utf-8")
    if marker not in text:
        raise SystemExit(f"{path} has no marker {marker!r}; add it where new entries belong")
    path.write_text(text.replace(marker, block + marker, 1), encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name", help="short lowercase name; also the API domain and the DB schema")
    parser.add_argument("description", help="one-line description of what the service owns")
    parser.add_argument("--no-outbox", action="store_true", help="service publishes no domain events")
    parser.add_argument("--date", default="2026-10-06", help="date stamped into the baseline migration")
    args = parser.parse_args()

    if not NAME_RE.match(args.name):
        raise SystemExit("name must be lowercase letters/digits, 2-21 chars, starting with a letter")
    root = PRODUCT / "services" / f"svc-{args.name}"
    if root.exists():
        raise SystemExit(f"{root} already exists; refusing to overwrite")

    values = {
        "NAME": args.name,
        "TITLE": args.name.capitalize(),
        "DESC": args.description.replace('"', "'"),
        "DATE": args.date,
    }
    pkg = root / "src" / f"wms_{args.name}"
    files = {
        root / "pyproject.toml": PYPROJECT,
        root / "alembic.ini": ALEMBIC_INI,
        root / "migrations" / "env.py": ENV_PY,
        root / "migrations" / "script.py.mako": MAKO,
        root / "migrations" / "versions" / "0001_baseline.py": MIGRATION_EMPTY if args.no_outbox else MIGRATION_OUTBOX,
        pkg / "__init__.py": INIT_PY,
        pkg / "settings.py": SETTINGS_PY,
        pkg / "routes.py": ROUTES_PY,
        pkg / "main.py": MAIN_PY,
        root / "tests" / "__init__.py": "",
        root / "tests" / "conftest.py": CONFTEST,
        root / "tests" / "test_routes.py": TEST_ROUTES,
        root / "tests" / "test_database.py": TEST_DB_PLAIN if args.no_outbox else TEST_DB_OUTBOX,
    }
    for path, template in files.items():
        write(path, render(template, **values))

    insert_before(COMPOSE, MARK_ANCHORS, render(COMPOSE_ANCHORS, **values))
    insert_before(COMPOSE, MARK_SERVICES, render(COMPOSE_SERVICES, **values))
    insert_before(GATEWAY, MARK_GATEWAY_ROUTERS, render(GATEWAY_ROUTER, **values))
    insert_before(GATEWAY, MARK_GATEWAY_SERVICES, render(GATEWAY_SERVICE, **values))

    print(f"created {root.relative_to(PRODUCT)} and wired Compose + gateway")
    print("next: poetry lock in the tools container, then scripts/check.ps1 services/svc-" + args.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
