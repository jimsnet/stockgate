"""Stores (custody units) and store kinds.

A store says *who has custody* of stock; a facility says *where it physically is*. A stock position is the
pair (facility, store), so moving stock between departments does not touch the building and vice versa.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.context import Session
from wms_common.errors import Conflict, NotFound, ProblemError
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql

from .common import (
    Admin,
    IfMatch,
    Reader,
    Row,
    check_version,
    count_and_rows,
    fetch_row,
    insert_row,
    like_pattern,
    new_id,
    provided,
    set_created,
    set_etag,
    update_row,
)
from .events import emit
from .fields import IdsQuery, LimitQuery, OffsetQuery, Page, StatusQuery, TextQuery
from .models import (
    StoreCreate,
    StoreKindCreate,
    StoreKindOut,
    StoreKindPatch,
    StoreOut,
    StorePatch,
)
from .stock_positions import require_store_empty

router = APIRouter(tags=["stores"])

_STORE_TAKEN = "STORE_CODE_TAKEN"
_KIND_TAKEN = "STORE_KIND_CODE_TAKEN"
_KIND_COLUMNS = {
    "code": Col("code"),
    "name": Col("name"),
    "alloc": Col("default_allocatable", "exact"),
    "status": Col("status", "exact"),
}
_STORE_COLUMNS = {
    "code": Col("code"),
    "name": Col("name"),
    "kind": Col("kind_code", "exact"),
    "department": Col("department_id", "exact"),
    "allocatable": Col("allocatable", "exact"),
    "status": Col("status", "exact"),
}


# --- store kinds -----------------------------------------------------------------------------------


@router.get("/store-kinds", summary="List store kinds (the tenant's vocabulary of custody types)")
async def list_store_kinds(
    principal: Reader,
    session: Session,
    q: TextQuery = None,
    status: StatusQuery = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 100,
    offset: OffsetQuery = 0,
) -> Page[StoreKindOut]:
    params: dict[str, object] = {"tenant": principal.tenant_id}
    where = ["tenant_id = :tenant", *filters_sql(_KIND_COLUMNS, filters, params)]
    if q:
        where.append("(code ILIKE :q ESCAPE '\\' OR name ILIKE :q ESCAPE '\\')")
        params["q"] = like_pattern(q)
    if status:
        where.append("status = :status")
        params["status"] = status
    total, rows = await count_and_rows(
        session,
        "SELECT * FROM catalog.store_kinds",
        " AND ".join(where),
        params,
        order_sql=order_sql(_KIND_COLUMNS, sort, "code"),
        limit=limit,
        offset=offset,
    )
    return Page[StoreKindOut](
        items=[StoreKindOut.model_validate(dict(r)) for r in rows], total=total, limit=limit, offset=offset
    )


@router.post("/store-kinds", status_code=201, summary="Create a store kind")
async def create_store_kind(
    body: StoreKindCreate, principal: Admin, session: Session, request: Request, response: Response
) -> StoreKindOut:
    row = await insert_row(
        session,
        "store_kinds",
        {
            "id": new_id(),
            "tenant_id": principal.tenant_id,
            "code": body.code,
            "name": body.name,
            "default_allocatable": body.default_allocatable,
        },
        actor=principal.user_id,
        taken_code=_KIND_TAKEN,
    )
    out = StoreKindOut.model_validate(dict(row))
    await emit(
        session,
        tenant_id=principal.tenant_id,
        actor=principal.user_id,
        aggregate="store_kind",
        verb="created",
        snapshot=out,
    )
    set_created(request, response, out.id, out.version)
    return out


@router.patch("/store-kinds/{kind_id}", summary="Rename or (de)activate a store kind")
async def patch_store_kind(
    kind_id: UUID,
    body: StoreKindPatch,
    principal: Admin,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> StoreKindOut:
    current = await fetch_row(session, "store_kinds", principal.tenant_id, kind_id, lock=True)
    if current is None:
        raise NotFound("Store kind not found", code="STORE_KIND_NOT_FOUND")
    check_version(if_match, current["version"])
    values = {k: v for k, v in provided(body).items() if current[k] != v}
    if values.get("status") == "inactive":
        in_use = await session.execute(
            text(
                "SELECT count(*) FROM catalog.stores "
                "WHERE tenant_id = :t AND kind_code = :k AND status = 'active'"
            ),
            {"t": principal.tenant_id, "k": current["code"]},
        )
        if in_use.scalar_one():
            raise Conflict("Active stores use this kind", code="STORE_KIND_IN_USE")
    if values:
        current = await update_row(
            session,
            "store_kinds",
            principal.tenant_id,
            kind_id,
            values,
            actor=principal.user_id,
            taken_code=_KIND_TAKEN,
        )
        out = StoreKindOut.model_validate(dict(current))
        await emit(
            session,
            tenant_id=principal.tenant_id,
            actor=principal.user_id,
            aggregate="store_kind",
            verb="updated",
            snapshot=out,
            changed=list(values),
        )
    else:
        out = StoreKindOut.model_validate(dict(current))
    set_etag(response, out.version)
    return out


# --- stores ----------------------------------------------------------------------------------------


async def _kind(session: AsyncSession, tenant_id: UUID, code: str) -> Row:
    result = await session.execute(
        text("SELECT * FROM catalog.store_kinds WHERE tenant_id = :t AND code = :c"),
        {"t": tenant_id, "c": code},
    )
    row = result.mappings().one_or_none()
    if row is None:
        raise ProblemError(
            "Unknown store kind", status=422, code="STORE_KIND_NOT_FOUND", extras={"kind": code}
        )
    if row["status"] != "active":
        raise Conflict("This store kind is inactive", code="STORE_KIND_INACTIVE")
    return row


async def _department(session: AsyncSession, tenant_id: UUID, department_id: UUID) -> None:
    row = await fetch_row(session, "departments", tenant_id, department_id)
    if row is None:
        raise ProblemError("Unknown department", status=422, code="DEPARTMENT_NOT_FOUND")
    if row["status"] != "active":
        raise Conflict("This department is inactive", code="DEPARTMENT_INACTIVE")


@router.get("/stores", summary="List stores")
async def list_stores(
    principal: Reader,
    session: Session,
    q: TextQuery = None,
    status: StatusQuery = None,
    kind_code: Annotated[str | None, Query(max_length=32)] = None,
    department_id: UUID | None = None,
    allocatable: bool | None = None,
    ids: IdsQuery = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 100,
    offset: OffsetQuery = 0,
) -> Page[StoreOut]:
    params: dict[str, object] = {"tenant": principal.tenant_id}
    where = ["tenant_id = :tenant", *filters_sql(_STORE_COLUMNS, filters, params)]
    if ids:
        where.append("id = ANY(:ids)")
        params["ids"] = ids
    if q:
        where.append("(code ILIKE :q ESCAPE '\\' OR name ILIKE :q ESCAPE '\\')")
        params["q"] = like_pattern(q)
    if status:
        where.append("status = :status")
        params["status"] = status
    if kind_code:
        where.append("kind_code = :kind")
        params["kind"] = kind_code
    if department_id:
        where.append("department_id = :department")
        params["department"] = department_id
    if allocatable is not None:
        where.append("allocatable = :allocatable")
        params["allocatable"] = allocatable
    total, rows = await count_and_rows(
        session,
        "SELECT * FROM catalog.stores",
        " AND ".join(where),
        params,
        order_sql=order_sql(_STORE_COLUMNS, sort, "is_default DESC, code"),
        limit=limit,
        offset=offset,
    )
    return Page[StoreOut](
        items=[StoreOut.model_validate(dict(r)) for r in rows], total=total, limit=limit, offset=offset
    )


@router.post("/stores", status_code=201, summary="Create a store")
async def create_store(
    body: StoreCreate, principal: Admin, session: Session, request: Request, response: Response
) -> StoreOut:
    kind = await _kind(session, principal.tenant_id, body.kind_code)
    if body.department_id is not None:
        await _department(session, principal.tenant_id, body.department_id)
    allocatable = kind["default_allocatable"] if body.allocatable is None else body.allocatable
    row = await insert_row(
        session,
        "stores",
        {
            "id": new_id(),
            "tenant_id": principal.tenant_id,
            "code": body.code,
            "name": body.name,
            "kind_code": body.kind_code,
            "department_id": body.department_id,
            "allocatable": allocatable,
        },
        actor=principal.user_id,
        taken_code=_STORE_TAKEN,
    )
    out = StoreOut.model_validate(dict(row))
    await emit(
        session,
        tenant_id=principal.tenant_id,
        actor=principal.user_id,
        aggregate="store",
        verb="created",
        snapshot=out,
    )
    set_created(request, response, out.id, out.version)
    return out


@router.get("/stores/{store_id}", summary="Get a store")
async def get_store(store_id: UUID, principal: Reader, session: Session, response: Response) -> StoreOut:
    row = await fetch_row(session, "stores", principal.tenant_id, store_id)
    if row is None:
        raise NotFound("Store not found", code="STORE_NOT_FOUND")
    out = StoreOut.model_validate(dict(row))
    set_etag(response, out.version)
    return out


@router.patch("/stores/{store_id}", summary="Rename, relink, set allocatable, make default, or deactivate")
async def patch_store(
    store_id: UUID,
    body: StorePatch,
    principal: Admin,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> StoreOut:
    tenant = principal.tenant_id
    current = await fetch_row(session, "stores", tenant, store_id, lock=True)
    if current is None:
        raise NotFound("Store not found", code="STORE_NOT_FOUND")
    check_version(if_match, current["version"])
    values = provided(body, nullable={"department_id"})

    if "kind_code" in values and values["kind_code"] != current["kind_code"]:
        await _kind(session, tenant, values["kind_code"])
    if values.get("department_id") is not None and values["department_id"] != current["department_id"]:
        await _department(session, tenant, values["department_id"])

    after = {**current, **values}
    if current["is_default"] and (after["status"] != "active" or not after["allocatable"]):
        raise Conflict(
            "The default store must stay active and allocatable; make another store the default first",
            code="DEFAULT_STORE_REQUIRED",
        )
    if after["status"] == "inactive" and current["status"] == "active":
        await require_store_empty(session, tenant, store_id)
    make_default = values.pop("is_default", None) is True and not current["is_default"]
    if make_default and (after["status"] != "active" or not after["allocatable"]):
        raise Conflict(
            "Only an active, allocatable store can be the default", code="STORE_NOT_ELIGIBLE_AS_DEFAULT"
        )
    values = {k: v for k, v in values.items() if current[k] != v}

    if make_default:
        # Release the old default first (one default per tenant is a unique index), then take it.
        old = (
            await session.execute(
                text("SELECT id FROM catalog.stores WHERE tenant_id = :t AND is_default FOR UPDATE"),
                {"t": tenant},
            )
        ).first()
        if old is not None:
            released = await update_row(
                session,
                "stores",
                tenant,
                old[0],
                {"is_default": False},
                actor=principal.user_id,
                taken_code=_STORE_TAKEN,
            )
            await emit(
                session,
                tenant_id=tenant,
                actor=principal.user_id,
                aggregate="store",
                verb="updated",
                snapshot=StoreOut.model_validate(dict(released)),
                changed=["is_default"],
            )
        values["is_default"] = True

    if values:
        current = await update_row(
            session, "stores", tenant, store_id, values, actor=principal.user_id, taken_code=_STORE_TAKEN
        )
        out = StoreOut.model_validate(dict(current))
        await emit(
            session,
            tenant_id=tenant,
            actor=principal.user_id,
            aggregate="store",
            verb="updated",
            snapshot=out,
            changed=list(values),
        )
    else:
        out = StoreOut.model_validate(dict(current))
    set_etag(response, out.version)
    return out
