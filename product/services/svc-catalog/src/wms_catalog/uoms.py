"""Units of measure. A SKU's base unit fixes how many decimals its quantities may carry."""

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
from .models import UomCreate, UomOut, UomPatch

router = APIRouter(prefix="/uoms", tags=["units of measure"])

_SELECT = "SELECT * FROM catalog.uoms"
_TAKEN = "UOM_CODE_TAKEN"
_COLUMNS = {
    "code": Col("code"),
    "name": Col("name"),
    "decimals": Col("decimal_places", "number"),
    "status": Col("status", "exact"),
}


@router.get("", summary="List units of measure")
async def list_uoms(
    principal: Reader,
    session: Session,
    q: TextQuery = None,
    status: StatusQuery = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 100,
    offset: OffsetQuery = 0,
) -> Page[UomOut]:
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
    return Page[UomOut](
        items=[UomOut.model_validate(dict(r)) for r in rows], total=total, limit=limit, offset=offset
    )


@router.post("", status_code=201, summary="Create a unit of measure")
async def create_uom(
    body: UomCreate, principal: Admin, session: Session, request: Request, response: Response
) -> UomOut:
    row = await insert_row(
        session,
        "uoms",
        {
            "id": new_id(),
            "tenant_id": principal.tenant_id,
            "code": body.code,
            "name": body.name,
            "decimal_places": body.decimal_places,
        },
        actor=principal.user_id,
        taken_code=_TAKEN,
    )
    out = UomOut.model_validate(dict(row))
    await emit(
        session,
        tenant_id=principal.tenant_id,
        actor=principal.user_id,
        aggregate="uom",
        verb="created",
        snapshot=out,
    )
    set_created(request, response, out.id, out.version)
    return out


@router.get("/{uom_id}", summary="Get a unit of measure")
async def get_uom(uom_id: UUID, principal: Reader, session: Session, response: Response) -> UomOut:
    row = await fetch_row(session, "uoms", principal.tenant_id, uom_id)
    if row is None:
        raise NotFound("Unit of measure not found", code="UOM_NOT_FOUND")
    out = UomOut.model_validate(dict(row))
    set_etag(response, out.version)
    return out


@router.patch("/{uom_id}", summary="Rename or (de)activate a unit of measure")
async def patch_uom(
    uom_id: UUID,
    body: UomPatch,
    principal: Admin,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> UomOut:
    current = await fetch_row(session, "uoms", principal.tenant_id, uom_id, lock=True)
    if current is None:
        raise NotFound("Unit of measure not found", code="UOM_NOT_FOUND")
    check_version(if_match, current["version"])
    values = {k: v for k, v in provided(body).items() if current[k] != v}
    if values.get("status") == "inactive":
        in_use = await session.execute(
            text(
                "SELECT count(*) FROM catalog.skus "
                "WHERE tenant_id = :t AND base_uom_id = :u AND status = 'active'"
            ),
            {"t": principal.tenant_id, "u": uom_id},
        )
        if in_use.scalar_one():
            raise Conflict("Active SKUs use this unit", code="UOM_IN_USE")
    if values:
        current = await update_row(
            session, "uoms", principal.tenant_id, uom_id, values, actor=principal.user_id, taken_code=_TAKEN
        )
        out = UomOut.model_validate(dict(current))
        await emit(
            session,
            tenant_id=principal.tenant_id,
            actor=principal.user_id,
            aggregate="uom",
            verb="updated",
            snapshot=out,
            changed=list(values),
        )
    else:
        out = UomOut.model_validate(dict(current))
    set_etag(response, out.version)
    return out
