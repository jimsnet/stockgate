"""HTTP-level behaviour: auth dependencies, problem+json, health, request ids."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

import httpx
import pytest
from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel

from wms_common.app import create_app
from wms_common.auth import Principal, TokenVerifier
from wms_common.context import AppContext, CurrentPrincipal, require_roles
from wms_common.errors import Conflict, ProblemError
from wms_common.health import HealthRegistry
from wms_common.settings import ServiceSettings

from .conftest import Keys


class Payload(BaseModel):
    quantity: int
    note: str = ""


def build_app(
    settings: ServiceSettings, verifier: TokenVerifier, health: HealthRegistry | None = None
) -> FastAPI:
    router = APIRouter()

    @router.get("/me")
    async def me(principal: CurrentPrincipal) -> dict[str, str]:
        return {"user": principal.user_id}

    @router.get("/approve")
    async def approve(
        principal: Annotated[Principal, Depends(require_roles("supervisor"))],
    ) -> dict[str, str]:
        return {"approved_by": principal.user_id}

    @router.post("/items")
    async def create_item(body: Payload) -> dict[str, int]:
        return {"quantity": body.quantity}

    @router.get("/conflict")
    async def conflict() -> None:
        raise Conflict("already there", code="DUPLICATE_THING", extras={"id": "42"})

    @router.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail: password=hunter2")

    @router.get("/teapot")
    async def teapot() -> None:
        raise ProblemError("short and stout", status=418, code="TEAPOT", title="Teapot")

    app = create_app(settings, title="demo", routers=[router], uses_db=False)
    # httpx's ASGITransport does not run lifespan; install the context the lifespan would build.
    app.state.ctx = AppContext(settings=settings, verifier=verifier, health=health or HealthRegistry())
    return app


@pytest.fixture
async def client(settings: ServiceSettings, verifier: TokenVerifier) -> AsyncIterator[httpx.AsyncClient]:
    app = build_app(settings, verifier)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        yield c


API = "/api/demo/v1"


async def test_no_token_is_401_problem(client: httpx.AsyncClient) -> None:
    r = await client.get(f"{API}/me")
    assert r.status_code == 401
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.headers["www-authenticate"] == "Bearer"
    body = r.json()
    assert body["code"] == "UNAUTHENTICATED"
    assert body["type"] == "urn:wms:error:unauthenticated"
    assert body["instance"] == f"{API}/me"


async def test_valid_token_ok(client: httpx.AsyncClient, keys: Keys) -> None:
    r = await client.get(f"{API}/me", headers={"Authorization": f"Bearer {keys.token()}"})
    assert r.status_code == 200
    assert r.json() == {"user": "user-1"}


async def test_wrong_role_is_403(client: httpx.AsyncClient, keys: Keys) -> None:
    r = await client.get(f"{API}/approve", headers={"Authorization": f"Bearer {keys.token()}"})
    assert r.status_code == 403
    assert r.json()["code"] == "ROLE_NOT_ALLOWED"


async def test_right_role_ok(client: httpx.AsyncClient, keys: Keys) -> None:
    r = await client.get(
        f"{API}/approve", headers={"Authorization": f"Bearer {keys.token(roles=['supervisor'])}"}
    )
    assert r.status_code == 200


async def test_non_bearer_scheme_rejected(client: httpx.AsyncClient, keys: Keys) -> None:
    r = await client.get(f"{API}/me", headers={"Authorization": f"Basic {keys.token()}"})
    assert r.status_code == 401


async def test_validation_error_does_not_echo_input(client: httpx.AsyncClient) -> None:
    r = await client.post(f"{API}/items", json={"quantity": "my-secret-value"})
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert body["extras"]["errors"][0]["loc"] == ["body", "quantity"]
    assert "my-secret-value" not in r.text


async def test_custom_problem_fields(client: httpx.AsyncClient) -> None:
    body = (await client.get(f"{API}/conflict")).json()
    assert body["status"] == 409 and body["code"] == "DUPLICATE_THING"
    assert body["extras"] == {"id": "42"}
    assert body["type"] == "urn:wms:error:duplicate-thing"


async def test_custom_status(client: httpx.AsyncClient) -> None:
    assert (await client.get(f"{API}/teapot")).status_code == 418


async def test_unhandled_error_hides_internals(client: httpx.AsyncClient) -> None:
    r = await client.get(f"{API}/boom")
    assert r.status_code == 500
    assert r.json()["code"] == "INTERNAL_ERROR"
    assert "hunter2" not in r.text and "secret internal" not in r.text


async def test_unknown_route_is_problem_404(client: httpx.AsyncClient) -> None:
    r = await client.get(f"{API}/nope")
    assert r.status_code == 404 and r.json()["code"] == "NOT_FOUND"


async def test_request_id_generated_and_echoed(client: httpx.AsyncClient) -> None:
    generated = (await client.get("/healthz")).headers["x-request-id"]
    assert len(generated) == 32
    echoed = await client.get("/healthz", headers={"X-Request-ID": "req-123"})
    assert echoed.headers["x-request-id"] == "req-123"
    unsafe = await client.get("/healthz", headers={"X-Request-ID": "bad id\twith spaces"})
    assert unsafe.headers["x-request-id"] != "bad id\twith spaces"


async def test_problem_includes_request_id(client: httpx.AsyncClient) -> None:
    r = await client.get(f"{API}/conflict", headers={"X-Request-ID": "trace-me"})
    assert r.json()["request_id"] == "trace-me"


async def test_liveness_and_readiness(settings: ServiceSettings, verifier: TokenVerifier) -> None:
    health = HealthRegistry()

    async def ok() -> None: ...

    async def broken() -> None:
        raise ConnectionError("down")

    health.add("database", ok)
    health.add("kafka", broken, required=False)
    app = build_app(settings, verifier, health)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.get("/healthz")).json() == {"status": "ok"}
        ready = await c.get("/readyz")
        assert ready.status_code == 200
        assert ready.json()["checks"] == {"database": "ok", "kafka": "degraded"}

        health.add("openbao", broken)  # required dependency down -> not ready
        not_ready = await c.get("/readyz")
        assert not_ready.status_code == 503
        assert not_ready.json()["checks"]["openbao"] == "failed"


async def test_openapi_and_docs_paths_use_service_prefix(client: httpx.AsyncClient) -> None:
    assert (await client.get(f"{API}/openapi.json")).status_code == 200
    assert (await client.get("/api/demo/docs")).status_code == 200
