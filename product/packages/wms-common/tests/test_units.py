"""Small pure-logic units: scopes, settings, logging, OpenBao client, DB URLs, outbox, telemetry switch."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import textwrap
from typing import Any
from uuid import UUID

import httpx
import pytest

from wms_common.db import build_url
from wms_common.log import REDACTED, JsonFormatter, redact, request_id_var
from wms_common.openbao import OpenBaoClient, OpenBaoError, read_approle_files
from wms_common.outbox import create_outbox_table, enqueue_event
from wms_common.scopes import FacilityScopes, scope_matches
from wms_common.settings import ServiceSettings
from wms_common.telemetry import setup_telemetry

# ---- scopes -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("*", "WH-01", True),
        ("*", "anything.at.all", True),
        ("WH-01", "WH-01", True),
        ("WH-01", "WH-01.A", False),
        ("WH-01.*", "WH-01", True),
        ("WH-01.*", "WH-01.A.3", True),
        ("WH-01.*", "WH-010", False),  # prefix must respect the dot boundary
        ("WH-01.*", "WH-02.A", False),
        ("WH-01.A.*", "WH-01", False),
    ],
)
def test_scope_matching(pattern: str, path: str, expected: bool) -> None:
    assert scope_matches(pattern, path) is expected


def test_empty_scopes_deny_everything() -> None:
    scopes = FacilityScopes([])
    assert not scopes and not scopes.allows("WH-01") and not scopes.unrestricted


# ---- settings ---------------------------------------------------------------


def test_issuers_parse_from_csv_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OIDC_ALLOWED_ISSUERS", "http://a/auth/realms/wms, https://b/auth/realms/wms ,")
    monkeypatch.setenv("TELEMETRY_ENABLED", "true")
    s = ServiceSettings(service="catalog")
    assert s.oidc_allowed_issuers == ["http://a/auth/realms/wms", "https://b/auth/realms/wms"]
    assert s.telemetry_enabled is True
    assert s.service_name == "svc-catalog"
    assert s.api_prefix == "/api/catalog/v1"


def test_telemetry_defaults_off() -> None:
    assert ServiceSettings(service="x").telemetry_enabled is False


# ---- logging ----------------------------------------------------------------


def test_redact_nested() -> None:
    cleaned = redact(
        {
            "user": "a",
            "password": "p",
            "nested": {"Authorization": "Bearer x", "ok": 1},
            "l": [{"api_key": "k"}],
        }
    )
    assert cleaned == {
        "user": "a",
        "password": REDACTED,
        "nested": {"Authorization": REDACTED, "ok": 1},
        "l": [{"api_key": REDACTED}],
    }


def test_json_formatter_includes_context_and_redacts() -> None:
    logger = logging.getLogger("t.fmt")
    record = logger.makeRecord(
        "t.fmt",
        logging.INFO,
        __file__,
        1,
        "hello %s",
        ("world",),
        None,
        extra={"client_secret": "s3", "qty": 3},
    )
    token = request_id_var.set("rid-1")
    try:
        out = json.loads(JsonFormatter("svc-x", "dev").format(record))
    finally:
        request_id_var.reset(token)
    assert out["msg"] == "hello world" and out["service"] == "svc-x" and out["request_id"] == "rid-1"
    assert out["client_secret"] == REDACTED and out["qty"] == 3


# ---- OpenBao client ---------------------------------------------------------


def _bao(handler: Any) -> OpenBaoClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://bao")
    return OpenBaoClient("http://bao", "role", "secret", http=http)


async def test_openbao_login_and_read() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path == "/v1/auth/approle/login":
            assert json.loads(request.content) == {"role_id": "role", "secret_id": "secret"}
            return httpx.Response(200, json={"auth": {"client_token": "tok"}})
        assert request.headers["x-vault-token"] == "tok"
        return httpx.Response(200, json={"data": {"data": {"a": "1", "port": 5432}}})

    client = _bao(handler)
    assert await client.read("wms/dev/x") == {"a": "1", "port": "5432"}
    assert seen == ["/v1/auth/approle/login", "/v1/secret/data/wms/dev/x"]


async def test_openbao_relogs_in_once_on_403() -> None:
    state = {"logins": 0, "reads": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/login"):
            state["logins"] += 1
            return httpx.Response(200, json={"auth": {"client_token": f"tok{state['logins']}"}})
        state["reads"] += 1
        if request.headers["x-vault-token"] == "tok1":
            return httpx.Response(403)
        return httpx.Response(200, json={"data": {"data": {"k": "v"}}})

    assert await _bao(handler).read("p") == {"k": "v"}
    assert state == {"logins": 2, "reads": 2}


async def test_openbao_permission_denied_is_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/login"):
            return httpx.Response(200, json={"auth": {"client_token": "t"}})
        return httpx.Response(403)

    with pytest.raises(OpenBaoError):
        await _bao(handler).read("wms/dev/db/inventory")


async def test_openbao_not_found_and_bad_login() -> None:
    def missing(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/login"):
            return httpx.Response(200, json={"auth": {"client_token": "t"}})
        return httpx.Response(404)

    with pytest.raises(OpenBaoError, match="not found"):
        await _bao(missing).read("nope")
    with pytest.raises(OpenBaoError, match="login failed"):
        await _bao(lambda r: httpx.Response(400)).login()


async def test_db_credentials_mapping() -> None:
    payload = {
        "host": "postgres",
        "port": "5432",
        "database": "wms",
        "schema": "catalog",
        "owner_username": "wms_catalog_owner",
        "owner_password": "o",
        "app_username": "wms_catalog_app",
        "app_password": "a",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/login"):
            return httpx.Response(200, json={"auth": {"client_token": "t"}})
        assert request.url.path == "/v1/secret/data/wms/dev/db/catalog"
        return httpx.Response(200, json={"data": {"data": payload}})

    creds = await _bao(handler).db_credentials("dev", "catalog")
    assert creds.port == 5432 and creds.app_username == "wms_catalog_app" and creds.schema == "catalog"


def test_approle_files_missing(tmp_path: Any) -> None:
    with pytest.raises(OpenBaoError):
        read_approle_files(str(tmp_path))
    (tmp_path / "role_id").write_text("r\n")
    (tmp_path / "secret_id").write_text("s\n")
    assert read_approle_files(str(tmp_path)) == ("r", "s")


# ---- db url -----------------------------------------------------------------


def test_build_url_escapes_special_characters() -> None:
    url = build_url("u", "p@ss:w/rd#?", "h", 5432, "wms")
    assert url.password == "p@ss:w/rd#?"
    # in the rendered URL string the password must be percent-escaped, never raw
    assert "p@ss:w/rd#?" not in url.render_as_string(hide_password=False)
    assert url.render_as_string(hide_password=True).count("***") == 1


# ---- outbox -----------------------------------------------------------------


class FakeSession:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, dict[str, Any]]] = []

    async def execute(self, stmt: Any, params: dict[str, Any]) -> None:
        self.calls.append((stmt, params))


async def test_enqueue_event_builds_envelope_and_topic() -> None:
    session = FakeSession()
    tenant = UUID("00000000-0000-4000-8000-000000000001")
    event_id = await enqueue_event(
        session,  # type: ignore[arg-type]
        domain="inventory",
        tenant_id=tenant,
        event_type="stock.received",
        aggregate_type="lot",
        aggregate_id="L-1",
        payload={"qty": "5"},
        actor="user-1",
    )
    _, params = session.calls[0]
    assert params["topic"] == "wms.inventory.events" and params["key"] == "L-1"
    envelope = json.loads(params["payload"])
    assert envelope["event_id"] == str(event_id)
    assert envelope["tenant_id"] == str(tenant) and envelope["actor"] == "user-1"
    assert envelope["schema_version"] == 1 and envelope["payload"] == {"qty": "5"}


def test_outbox_migration_grants_worker_only_what_it_needs() -> None:
    class Op:
        statements: list[str] = []

        def execute(self, sql: str) -> None:
            self.statements.append(" ".join(sql.split()))

    op = Op()
    create_outbox_table(op, "catalog")
    text = "\n".join(op.statements)
    assert "CREATE TABLE catalog.outbox" in text
    assert "GRANT SELECT, UPDATE, DELETE ON catalog.outbox TO wms_worker_app" in text
    assert "INSERT" not in text.split("GRANT", 1)[1]


# ---- telemetry switch -------------------------------------------------------


def test_disabled_telemetry_never_imports_the_sdk() -> None:
    code = textwrap.dedent(
        """
        import sys
        from wms_common.settings import ServiceSettings
        from wms_common.telemetry import setup_telemetry
        assert setup_telemetry(ServiceSettings(service="x", telemetry_enabled=False)) is False
        loaded = sorted(m for m in sys.modules if m.startswith("opentelemetry"))
        assert not loaded, loaded
        print("ok")
        """
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)  # noqa: S603
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"


def test_enabled_telemetry_starts_without_a_collector() -> None:
    settings = ServiceSettings(
        service="x", telemetry_enabled=True, otel_exporter_otlp_endpoint="http://127.0.0.1:1"
    )
    assert setup_telemetry(settings) is True


async def test_job_database_uses_database_url_without_openbao() -> None:
    from wms_common.db import Database
    from wms_common.jobs import job_database

    settings = ServiceSettings(service="demo", database_url="postgresql+psycopg://u:p@localhost:5432/x")
    async with job_database(settings) as db:
        assert isinstance(db, Database)
