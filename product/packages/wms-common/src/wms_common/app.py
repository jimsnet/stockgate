"""FastAPI application factory shared by all services."""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import APIRouter, FastAPI, Request, Response

from . import __version__
from .auth import JwksCache, TokenVerifier
from .context import AppContext
from .db import database_for_runtime
from .errors import install_error_handlers
from .health import HealthRegistry, health_router
from .log import configure_logging, request_id_var
from .openbao import OpenBaoClient, read_approle_files
from .settings import ServiceSettings
from .telemetry import setup_telemetry

logger = logging.getLogger(__name__)

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_QUIET_PATHS = {"/healthz", "/readyz"}

Hook = Callable[[AppContext], Awaitable[None]]


def _approle_present(directory: str) -> bool:
    return (Path(directory) / "role_id").is_file()


def create_app(
    settings: ServiceSettings,
    *,
    title: str,
    version: str = __version__,
    routers: Sequence[APIRouter] = (),
    uses_db: bool = True,
    on_startup: Hook | None = None,
    on_shutdown: Hook | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level, settings.service_name, settings.wms_env)

        http = httpx.AsyncClient()
        openbao: OpenBaoClient | None = None
        needs_openbao = uses_db and not settings.database_url
        if needs_openbao or _approle_present(settings.approle_dir):
            role_id, secret_id = read_approle_files(settings.approle_dir)
            openbao = OpenBaoClient(settings.openbao_addr, role_id, secret_id)
            await openbao.login_with_retry(settings.openbao_startup_timeout_s)

        health = HealthRegistry()
        jwks = JwksCache(
            settings.oidc_jwks_url,
            http,
            ttl_s=settings.oidc_jwks_ttl_s,
            min_refresh_s=settings.oidc_jwks_min_refresh_s,
        )
        ctx = AppContext(
            settings=settings, verifier=TokenVerifier(settings, jwks), health=health, openbao=openbao
        )
        if uses_db:
            ctx.db = await database_for_runtime(settings, openbao)
            health.add("database", ctx.db.ping)
        app.state.ctx = ctx

        setup_telemetry(settings, app, ctx.db.engine if ctx.db else None)
        if on_startup:
            await on_startup(ctx)
        logger.info("service started", extra={"version": version})
        try:
            yield
        finally:
            if on_shutdown:
                await on_shutdown(ctx)
            if ctx.db:
                await ctx.db.dispose()
            if openbao:
                await openbao.aclose()
            await http.aclose()

    app = FastAPI(
        title=title,
        version=version,
        lifespan=lifespan,
        openapi_url=f"{settings.api_prefix}/openapi.json",
        docs_url=f"/api/{settings.service}/docs",
        redoc_url=None,
    )
    install_error_handlers(app, settings.error_type_base)

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path not in _QUIET_PATHS:
            logging.getLogger("wms.access").info(
                "request",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
        return response

    app.include_router(_lazy_health_router(app))
    for router in routers:
        app.include_router(router, prefix=settings.api_prefix)
    return app


def _lazy_health_router(app: FastAPI) -> APIRouter:
    """Health router bound to the registry that is created during lifespan startup."""

    class _Proxy(HealthRegistry):
        async def run(self, timeout_s: float = 2.0) -> tuple[bool, dict[str, str]]:
            ctx = getattr(app.state, "ctx", None)
            if ctx is None:
                return False, {"startup": "pending"}
            result: tuple[bool, dict[str, str]] = await ctx.health.run(timeout_s)
            return result

    return health_router(_Proxy())
