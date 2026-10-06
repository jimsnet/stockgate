"""Shared building blocks of the catalog API: roles, paging, optimistic concurrency, persistence."""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import Depends, Header, Request, Response
from pydantic import BaseModel
from sqlalchemy import RowMapping, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session, require_roles
from wms_common.errors import Conflict, ProblemError

from .defaults import ensure_defaults

# --- roles -----------------------------------------------------------------------------------------
# Reads: every role that works with stock needs the master data (and so does the service account).
# Writes: tenant configuration is an administrator task; supervisors also maintain the item master.

ADMIN_ROLES = ("platform_admin", "tenant_admin")
READ_ROLES = (*ADMIN_ROLES, "supervisor", "quality_inspector", "operator", "viewer", "service_worker")
SKU_WRITE_ROLES = (*ADMIN_ROLES, "supervisor")

_read = require_roles(*READ_ROLES)
_admin = require_roles(*ADMIN_ROLES)
_sku_write = require_roles(*SKU_WRITE_ROLES)


async def reader(principal: Annotated[Principal, Depends(_read)], session: Session) -> Principal:
    await ensure_defaults(session, principal.tenant_id)
    return principal


async def admin(principal: Annotated[Principal, Depends(_admin)], session: Session) -> Principal:
    await ensure_defaults(session, principal.tenant_id)
    return principal


async def sku_writer(principal: Annotated[Principal, Depends(_sku_write)], session: Session) -> Principal:
    await ensure_defaults(session, principal.tenant_id)
    return principal


Reader = Annotated[Principal, Depends(reader)]
Admin = Annotated[Principal, Depends(admin)]
SkuWriter = Annotated[Principal, Depends(sku_writer)]

# --- request helpers -------------------------------------------------------------------------------


def like_pattern(term: str) -> str:
    """Contains-match pattern with LIKE wildcards in the user's text neutralised (use ``ESCAPE '\\'``)."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def provided(patch: BaseModel, *, nullable: Collection[str] = ()) -> dict[str, Any]:
    """The fields the client actually sent. Sending ``null`` is only valid for ``nullable`` fields."""
    values: dict[str, Any] = {}
    for name in patch.model_fields_set:
        value = getattr(patch, name)
        if value is None and name not in nullable:
            raise ProblemError(
                f"{name} cannot be null", status=422, code="NULL_NOT_ALLOWED", extras={"field": name}
            )
        values[name] = value
    return values


# --- optimistic concurrency ------------------------------------------------------------------------

_ETAG = re.compile(r'^(?:W/)?"?(\d{1,9})"?$')


def check_version(if_match: str | None, current: int) -> None:
    """``If-Match`` is optional; when sent it must name the version the client edited."""
    if if_match is None or if_match.strip() == "*":
        return
    match = _ETAG.match(if_match.strip())
    if match is None:
        raise ProblemError(
            "If-Match must be an entity tag", status=400, code="INVALID_IF_MATCH", title="Bad request"
        )
    if int(match.group(1)) != current:
        raise ProblemError(
            "This record was changed by someone else; reload and try again",
            status=412,
            code="VERSION_MISMATCH",
            title="Precondition failed",
            extras={"current_version": current},
        )


IfMatch = Annotated[str | None, Header(alias="If-Match")]


def set_etag(response: Response, version: int) -> None:
    response.headers["ETag"] = f'"{version}"'


def set_created(request: Request, response: Response, row_id: UUID, version: int) -> None:
    response.headers["Location"] = f"{request.url.path.rstrip('/')}/{row_id}"
    set_etag(response, version)


# --- persistence helpers ---------------------------------------------------------------------------

Row = RowMapping


def translate_integrity(exc: IntegrityError, taken_code: str) -> ProblemError:
    """Map a constraint violation that slipped past our pre-checks (a race) to a stable problem."""
    sqlstate = getattr(exc.orig, "sqlstate", None)
    if sqlstate == "23505":
        return Conflict("A record with this code already exists", code=taken_code)
    if sqlstate == "23503":
        return ProblemError("A referenced record does not exist", status=422, code="REFERENCE_NOT_FOUND")
    return ProblemError("The change violates a data rule", status=422, code="CONSTRAINT_VIOLATION")


async def insert_row(
    session: AsyncSession, table: str, values: Mapping[str, Any], *, actor: str, taken_code: str
) -> Row:
    columns = [*values, "created_by", "updated_by"]
    placeholders = ", ".join(f":{c}" for c in columns)
    statement = f"INSERT INTO catalog.{table} ({', '.join(columns)}) VALUES ({placeholders}) RETURNING *"  # noqa: S608
    try:
        result = await session.execute(text(statement), {**values, "created_by": actor, "updated_by": actor})
    except IntegrityError as exc:
        raise translate_integrity(exc, taken_code) from exc
    return result.mappings().one()


async def update_row(
    session: AsyncSession,
    table: str,
    tenant_id: UUID,
    row_id: UUID,
    values: Mapping[str, Any],
    *,
    actor: str,
    taken_code: str,
) -> Row:
    """``values`` keys are column names chosen by our own code, never request input."""
    sets = ", ".join(f"{column} = :{column}" for column in values)
    statement = (
        f"UPDATE catalog.{table} SET {sets}, version = version + 1, updated_at = now(), "  # noqa: S608
        "updated_by = :_actor WHERE tenant_id = :_tenant AND id = :_id RETURNING *"
    )
    try:
        result = await session.execute(
            text(statement), {**values, "_actor": actor, "_tenant": tenant_id, "_id": row_id}
        )
    except IntegrityError as exc:
        raise translate_integrity(exc, taken_code) from exc
    return result.mappings().one()


async def fetch_row(
    session: AsyncSession, table: str, tenant_id: UUID, row_id: UUID, *, lock: bool = False
) -> Row | None:
    statement = f"SELECT * FROM catalog.{table} WHERE tenant_id = :t AND id = :i"  # noqa: S608
    if lock:
        statement += " FOR UPDATE"
    result = await session.execute(text(statement), {"t": tenant_id, "i": row_id})
    return result.mappings().one_or_none()


async def count_and_rows(
    session: AsyncSession,
    select_sql: str,
    where_sql: str,
    params: Mapping[str, Any],
    *,
    order_sql: str,
    limit: int,
    offset: int,
) -> tuple[int, Sequence[Row]]:
    """Run a filtered, ordered, paged query plus its total. SQL fragments are fixed by the caller."""
    count_sql = f"SELECT count(*) FROM ({select_sql} WHERE {where_sql}) q"  # noqa: S608
    total = (await session.execute(text(count_sql), params)).scalar_one()
    page_sql = f"{select_sql} WHERE {where_sql} ORDER BY {order_sql} LIMIT :_limit OFFSET :_offset"  # noqa: S608
    rows = (await session.execute(text(page_sql), {**params, "_limit": limit, "_offset": offset})).mappings()
    return int(total), rows.all()


def new_id() -> UUID:
    return uuid4()
