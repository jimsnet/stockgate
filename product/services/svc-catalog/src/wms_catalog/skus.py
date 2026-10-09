"""SKUs (the item master) with their tracking, QR and QC policies (ADR-012).

``sku_code``, ``tracking_mode`` and the base unit never change once a SKU exists: stock, QR codes and
quantities are interpreted through them. A wrong SKU is deactivated and a new one created.
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.context import Session
from wms_common.errors import Conflict, NotFound, ProblemError
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql

from .common import (
    IfMatch,
    Reader,
    Row,
    SkuWriter,
    check_version,
    count_and_rows,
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
from .models import ItemType, SkuCreate, SkuOut, SkuPatch, TrackingMode

router = APIRouter(prefix="/skus", tags=["skus"])

_SELECT = (
    "SELECT s.*, u.code AS base_uom_code FROM catalog.skus s "
    "JOIN catalog.uoms u ON u.tenant_id = s.tenant_id AND u.id = s.base_uom_id"
)
_COLUMNS = {
    "code": Col("s.sku_code"),
    "name": Col("s.name"),
    "type": Col("s.item_type", "exact"),
    "mode": Col("s.tracking_mode", "exact"),
    "uom": Col("u.code"),
    "qc": Col("s.requires_qc", "exact"),
    "tax": Col("s.tax_category", "exact"),
    "price": Col("s.sale_price"),
    "status": Col("s.status", "exact"),
}
_TAKEN = "SKU_CODE_TAKEN"


async def _check_gtin_free(session: AsyncSession, tenant_id: UUID, gtin: str, sku_id: UUID | None) -> None:
    taken = await session.execute(
        text(
            "SELECT sku_code FROM catalog.skus WHERE tenant_id = :t AND gtin = :g AND id IS DISTINCT FROM :i"
        ),
        {"t": tenant_id, "g": gtin, "i": sku_id},
    )
    other = taken.scalar_one_or_none()
    if other is not None:
        raise Conflict("Another SKU already has this GTIN", code="GTIN_TAKEN", extras={"sku_code": other})


async def _fetch(session: AsyncSession, tenant_id: UUID, sku_id: UUID) -> Row | None:
    result = await session.execute(
        text(f"{_SELECT} WHERE s.tenant_id = :t AND s.id = :i"),  # noqa: S608
        {"t": tenant_id, "i": sku_id},
    )
    return result.mappings().one_or_none()


@router.get("", summary="List SKUs")
async def list_skus(
    principal: Reader,
    session: Session,
    q: TextQuery = None,
    status: StatusQuery = None,
    tracking_mode: Annotated[TrackingMode | None, Query()] = None,
    item_type: Annotated[list[ItemType] | None, Query(max_length=3)] = None,
    category: Annotated[str | None, Query(max_length=100)] = None,
    gtin: Annotated[
        str | None, Query(pattern=r"^[0-9]{8,14}$", description="Exact GTIN (8, 12, 13 or 14 digits)")
    ] = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[SkuOut]:
    params: dict[str, Any] = {"tenant": principal.tenant_id}
    where = ["s.tenant_id = :tenant", *filters_sql(_COLUMNS, filters, params)]
    if q:
        where.append(
            "(s.sku_code ILIKE :q ESCAPE '\\' OR s.name ILIKE :q ESCAPE '\\' OR s.gtin ILIKE :q ESCAPE '\\')"
        )
        params["q"] = like_pattern(q)
    if gtin:
        where.append("s.gtin = :gtin")
        params["gtin"] = gtin.zfill(14)
    if status:
        where.append("s.status = :status")
        params["status"] = status
    if tracking_mode:
        where.append("s.tracking_mode = :mode")
        params["mode"] = tracking_mode
    if item_type:
        where.append("s.item_type = ANY(CAST(:types AS text[]))")
        params["types"] = list(item_type)
    if category:
        where.append("s.category = :category")
        params["category"] = category
    total, rows = await count_and_rows(
        session,
        _SELECT,
        " AND ".join(where),
        params,
        order_sql=order_sql(_COLUMNS, sort, "s.sku_code"),
        limit=limit,
        offset=offset,
    )
    return Page[SkuOut](
        items=[SkuOut.model_validate(dict(r)) for r in rows], total=total, limit=limit, offset=offset
    )


@router.get("/categories", summary="Categories in use (for suggestions while editing)")
async def list_categories(principal: Reader, session: Session) -> list[str]:
    result = await session.execute(
        text(
            "SELECT DISTINCT category FROM catalog.skus "
            "WHERE tenant_id = :t AND category IS NOT NULL ORDER BY category LIMIT 500"
        ),
        {"t": principal.tenant_id},
    )
    return [category for (category,) in result]


@router.post("", status_code=201, summary="Create a SKU")
async def create_sku(
    body: SkuCreate, principal: SkuWriter, session: Session, request: Request, response: Response
) -> SkuOut:
    uom = (
        (
            await session.execute(
                text("SELECT id, status FROM catalog.uoms WHERE tenant_id = :t AND code = :c"),
                {"t": principal.tenant_id, "c": body.base_uom_code},
            )
        )
        .mappings()
        .one_or_none()
    )
    if uom is None:
        raise ProblemError("Unknown unit of measure", status=422, code="UOM_NOT_FOUND")
    if uom["status"] != "active":
        raise Conflict("This unit of measure is inactive", code="UOM_INACTIVE")
    if body.gtin:
        await _check_gtin_free(session, principal.tenant_id, body.gtin, None)
    row = await insert_row(
        session,
        "skus",
        {
            "id": new_id(),
            "tenant_id": principal.tenant_id,
            "sku_code": body.sku_code,
            "name": body.name,
            "description": body.description or None,
            "category": body.category,
            "gtin": body.gtin,
            "item_type": body.item_type,
            "tracking_mode": body.tracking_mode,
            "serialize_on": body.serialize_on,
            "base_uom_id": uom["id"],
            "shelf_life_days": body.shelf_life_days,
            "default_block_size": body.default_block_size,
            "requires_qc": body.requires_qc,
            "re_qc_on_transfer": body.re_qc_on_transfer,
            "tax_category": body.tax_category,
            "hsn_code": body.hsn_code,
            "purchase_price": body.purchase_price,
            "sale_price": body.sale_price,
        },
        actor=principal.user_id,
        taken_code=_TAKEN,
    )
    out = SkuOut.model_validate({**row, "base_uom_code": body.base_uom_code})
    await emit(
        session,
        tenant_id=principal.tenant_id,
        actor=principal.user_id,
        aggregate="sku",
        verb="created",
        snapshot=out,
    )
    set_created(request, response, out.id, out.version)
    return out


@router.get("/{sku_id}", summary="Get a SKU")
async def get_sku(sku_id: UUID, principal: Reader, session: Session, response: Response) -> SkuOut:
    row = await _fetch(session, principal.tenant_id, sku_id)
    if row is None:
        raise NotFound("SKU not found", code="SKU_NOT_FOUND")
    out = SkuOut.model_validate(dict(row))
    set_etag(response, out.version)
    return out


@router.patch("/{sku_id}", summary="Update a SKU's description and policies, or (de)activate it")
async def patch_sku(
    sku_id: UUID,
    body: SkuPatch,
    principal: SkuWriter,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> SkuOut:
    tenant = principal.tenant_id
    locked = await session.execute(
        text("SELECT id FROM catalog.skus WHERE tenant_id = :t AND id = :i FOR UPDATE"),
        {"t": tenant, "i": sku_id},
    )
    current = await _fetch(session, tenant, sku_id) if locked.first() else None
    if current is None:
        raise NotFound("SKU not found", code="SKU_NOT_FOUND")
    check_version(if_match, current["version"])
    values = provided(
        body,
        nullable={
            "description", "category", "gtin", "shelf_life_days", "default_block_size",
            "tax_category", "hsn_code", "purchase_price", "sale_price",
        },
    )  # fmt: skip
    if "description" in values and not values["description"]:
        values["description"] = None
    if values.get("gtin") and values["gtin"] != current["gtin"]:
        await _check_gtin_free(session, tenant, values["gtin"], sku_id)

    if "serialize_on" in values and current["tracking_mode"] != "serialized_item":
        raise ProblemError(
            "serialize_on applies to serialized_item SKUs only",
            status=422,
            code="SERIALIZE_ON_NOT_APPLICABLE",
        )
    if values.get("default_block_size") is not None and current["tracking_mode"] == "lot_quantity":
        raise ProblemError(
            "default_block_size does not apply to lot_quantity SKUs",
            status=422,
            code="BLOCK_SIZE_NOT_APPLICABLE",
        )

    changes = {k: v for k, v in values.items() if current[k] != v}
    if changes:
        updated = await update_row(
            session, "skus", tenant, sku_id, changes, actor=principal.user_id, taken_code=_TAKEN
        )
        out = SkuOut.model_validate({**updated, "base_uom_code": current["base_uom_code"]})
        await emit(
            session,
            tenant_id=tenant,
            actor=principal.user_id,
            aggregate="sku",
            verb="updated",
            snapshot=out,
            changed=list(changes),
        )
    else:
        out = SkuOut.model_validate(dict(current))
    set_etag(response, out.version)
    return out
