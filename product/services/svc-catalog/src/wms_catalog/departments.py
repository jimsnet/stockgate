"""Departments: the organisational units that own stores and request stock."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request, Response
from sqlalchemy import text
from wms_common.context import Session
from wms_common.errors import Conflict, NotFound
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql

from .common import (
    Admin,
    IfMatch,
    Reader,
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
from .fields import LimitQuery, OffsetQuery, Page, StatusQuery, TextQuery
from .models import DepartmentCreate, DepartmentOut, DepartmentPatch

router = APIRouter(prefix="/departments", tags=["departments"])

_SELECT = "SELECT * FROM catalog.departments"
_TAKEN = "DEPARTMENT_CODE_TAKEN"
_COLUMNS = {"code": Col("code"), "name": Col("name"), "status": Col("status", "exact")}


@router.get("", summary="List departments")
async def list_departments(
    principal: Reader,
    session: Session,
    q: TextQuery = None,
    status: StatusQuery = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[DepartmentOut]:
    params: dict[str, object] = {"tenant": principal.tenant_id}
    where = ["tenant_id = :tenant", *filters_sql(_COLUMNS, filters, params)]
    if q:
        where.append("(code ILIKE :q ESCAPE '\\' OR name ILIKE :q ESCAPE '\\')")
        params["q"] = like_pattern(q)
    if status:
        where.append("status = :status")
        params["status"] = status
    total, rows = await count_and_rows(
        session,
        _SELECT,
        " AND ".join(where),
        params,
        order_sql=order_sql(_COLUMNS, sort, "code"),
        limit=limit,
        offset=offset,
    )
    items = [DepartmentOut.model_validate(dict(r)) for r in rows]
    return Page[DepartmentOut](items=items, total=total, limit=limit, offset=offset)


@router.post("", status_code=201, summary="Create a department")
async def create_department(
    body: DepartmentCreate, principal: Admin, session: Session, request: Request, response: Response
) -> DepartmentOut:
    row = await insert_row(
        session,
        "departments",
        {"id": new_id(), "tenant_id": principal.tenant_id, "code": body.code, "name": body.name},
        actor=principal.user_id,
        taken_code=_TAKEN,
    )
    out = DepartmentOut.model_validate(dict(row))
    await emit(
        session,
        tenant_id=principal.tenant_id,
        actor=principal.user_id,
        aggregate="department",
        verb="created",
        snapshot=out,
    )
    set_created(request, response, out.id, out.version)
    return out


@router.get("/{department_id}", summary="Get a department")
async def get_department(
    department_id: UUID, principal: Reader, session: Session, response: Response
) -> DepartmentOut:
    row = await fetch_row(session, "departments", principal.tenant_id, department_id)
    if row is None:
        raise NotFound("Department not found", code="DEPARTMENT_NOT_FOUND")
    out = DepartmentOut.model_validate(dict(row))
    set_etag(response, out.version)
    return out


@router.patch("/{department_id}", summary="Rename or (de)activate a department")
async def patch_department(
    department_id: UUID,
    body: DepartmentPatch,
    principal: Admin,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> DepartmentOut:
    current = await fetch_row(session, "departments", principal.tenant_id, department_id, lock=True)
    if current is None:
        raise NotFound("Department not found", code="DEPARTMENT_NOT_FOUND")
    check_version(if_match, current["version"])
    values = provided(body)
    if values.get("status") == "inactive" and current["status"] == "active":
        in_use = await session.execute(
            text(
                "SELECT count(*) FROM catalog.stores "
                "WHERE tenant_id = :t AND department_id = :d AND status = 'active'"
            ),
            {"t": principal.tenant_id, "d": department_id},
        )
        if in_use.scalar_one():
            raise Conflict("Active stores are linked to this department", code="DEPARTMENT_IN_USE")
    values = {k: v for k, v in values.items() if current[k] != v}
    if values:
        current = await update_row(
            session,
            "departments",
            principal.tenant_id,
            department_id,
            values,
            actor=principal.user_id,
            taken_code=_TAKEN,
        )
        out = DepartmentOut.model_validate(dict(current))
        await emit(
            session,
            tenant_id=principal.tenant_id,
            actor=principal.user_id,
            aggregate="department",
            verb="updated",
            snapshot=out,
            changed=list(values),
        )
    else:
        out = DepartmentOut.model_validate(dict(current))
    set_etag(response, out.version)
    return out
