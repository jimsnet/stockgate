"""Per-process application context and the FastAPI dependencies built on it."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from .auth import Principal, TokenVerifier
from .db import Database
from .errors import Forbidden, Unauthenticated
from .health import HealthRegistry
from .openbao import OpenBaoClient
from .settings import ServiceSettings


@dataclass
class AppContext:
    settings: ServiceSettings
    verifier: TokenVerifier
    health: HealthRegistry
    db: Database | None = None
    openbao: OpenBaoClient | None = None


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx  # type: ignore[no-any-return]


Ctx = Annotated[AppContext, Depends(get_ctx)]


async def get_principal(request: Request, ctx: Ctx) -> Principal:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise Unauthenticated("Missing bearer token")
    return await ctx.verifier.verify(token.strip())


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]


def require_roles(*roles: str) -> Callable[..., Coroutine[Any, Any, Principal]]:
    """Dependency factory: caller must hold at least one of ``roles`` (default deny)."""
    if not roles:
        raise ValueError("require_roles needs at least one role")

    async def dependency(principal: CurrentPrincipal) -> Principal:
        if not principal.has_any_role(*roles):
            raise Forbidden("Your role does not allow this action", code="ROLE_NOT_ALLOWED")
        return principal

    return dependency


async def get_session(ctx: Ctx) -> AsyncIterator[AsyncSession]:
    if ctx.db is None:
        raise RuntimeError("database not configured for this service")
    async with ctx.db.session() as session:
        yield session


# scope="function": the transaction commits (or rolls back) as soon as the handler returns, BEFORE the
# response is sent. With the default request scope a client could receive "201 Created" and read stale data
# (or the commit could fail after success was already reported).
Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
