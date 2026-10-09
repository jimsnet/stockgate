"""Suppliers and the QR profile that reads the codes on their packs (P2-Q03a, ADR-012).

Administrators and supervisors maintain suppliers. Everyone who receives stock may parse a scan with a
supplier's profile (receiving pre-fills from it); trying an unsaved profile is for the people editing it.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request, Response
from psycopg.types.json import Jsonb
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.context import Session
from wms_common.errors import NotFound, ProblemError
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql

from .common import (
    IfMatch,
    Reader,
    SupplierWriter,
    as_jsonb,
    check_version,
    count_and_rows,
    fetch_row,
    insert_row,
    like_pattern,
    new_id,
    plain_json,
    provided,
    set_created,
    set_etag,
    update_row,
)
from .events import emit
from .fields import LimitQuery, OffsetQuery, Page, StatusQuery, TextQuery
from .models import (
    ParseIn,
    ProfileTestIn,
    SupplierCreate,
    SupplierMatch,
    SupplierMatches,
    SupplierOut,
    SupplierPatch,
)
from .qr_profile import Parsed, parse

router = APIRouter(prefix="/suppliers", tags=["suppliers"])

_SELECT = "SELECT * FROM catalog.suppliers"
_TAKEN = "SUPPLIER_CODE_TAKEN"
_OPTIONAL_TEXT = ("contact_name", "email", "phone", "notes")
_COMMERCIAL = ("tax_id", "address", "currency", "payment_terms_days")
_IDENTIFY_LIMIT = 500
_COLUMNS = {
    "code": Col("code"),
    "name": Col("name"),
    "contact": Col("concat_ws(' ', contact_name, email, phone)"),
    "qr": Col("qr_profile ->> 'parser'", "exact"),
    "tax_id": Col("tax_id"),
    "region": Col("address ->> 'region'", "exact"),
    "status": Col("status", "exact"),
}


def _not_found() -> NotFound:
    return NotFound("Supplier not found", code="SUPPLIER_NOT_FOUND")


async def _supplier(session: AsyncSession, tenant_id: UUID, supplier_id: UUID, *, lock: bool = False) -> Any:
    row = await fetch_row(session, "suppliers", tenant_id, supplier_id, lock=lock)
    if row is None:
        raise _not_found()
    return row


@router.get("", summary="List suppliers")
async def list_suppliers(
    principal: Reader,
    session: Session,
    q: TextQuery = None,
    status: StatusQuery = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[SupplierOut]:
    params: dict[str, Any] = {"tenant": principal.tenant_id}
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
    items = [SupplierOut.model_validate(dict(r)) for r in rows]
    return Page[SupplierOut](items=items, total=total, limit=limit, offset=offset)


@router.post("", status_code=201, summary="Create a supplier")
async def create_supplier(
    body: SupplierCreate, principal: SupplierWriter, session: Session, request: Request, response: Response
) -> SupplierOut:
    values: dict[str, Any] = {
        "id": new_id(),
        "tenant_id": principal.tenant_id,
        "code": body.code,
        "name": body.name,
    }
    for field in _OPTIONAL_TEXT:
        values[field] = getattr(body, field) or None
    values["qr_profile"] = Jsonb(body.qr_profile.model_dump(mode="json"))
    for field in _COMMERCIAL:
        values[field] = getattr(body, field)
    plain_json(values, ("address",))
    values = as_jsonb(values, ("address",))
    row = await insert_row(session, "suppliers", values, actor=principal.user_id, taken_code=_TAKEN)
    out = SupplierOut.model_validate(dict(row))
    await emit(
        session,
        tenant_id=principal.tenant_id,
        actor=principal.user_id,
        aggregate="supplier",
        verb="created",
        snapshot=out,
    )
    set_created(request, response, out.id, out.version)
    return out


@router.post("/qr-profile/test", summary="Try a QR profile that is not saved yet on a sample scan")
async def test_profile(body: ProfileTestIn, principal: SupplierWriter) -> Parsed:
    return parse(body.qr_profile, body.value)


@router.post("/identify", summary="Find the active suppliers whose QR profile reads a scan")
async def identify(body: ParseIn, principal: Reader, session: Session) -> SupplierMatches:
    """Receiving can start from a label instead of a supplier. Suppliers with a ``url_template`` or ``regex``
    profile come first (those describe that supplier's own labels); GS1 reads any supplier's GS1 label, so
    several GS1 suppliers may all match. ``opaque`` accepts any text and is never suggested."""
    result = await session.execute(
        text(
            f"{_SELECT} WHERE tenant_id = :tenant AND status = 'active'"
            " AND qr_profile->>'parser' <> 'opaque' ORDER BY code LIMIT :limit"
        ),
        {"tenant": principal.tenant_id, "limit": _IDENTIFY_LIMIT},
    )
    matches: list[SupplierMatch] = []
    for row in result.mappings():
        supplier = SupplierOut.model_validate(dict(row))
        try:
            parsed = parse(supplier.qr_profile, body.value)
        except ProblemError:
            continue
        matches.append(
            SupplierMatch(
                id=supplier.id,
                code=supplier.code,
                name=supplier.name,
                parser=supplier.qr_profile.parser,
                parsed=parsed,
            )
        )
    matches.sort(key=lambda m: m.parser == "gs1")
    return SupplierMatches(items=matches)


@router.get("/{supplier_id}", summary="Get a supplier")
async def get_supplier(
    supplier_id: UUID, principal: Reader, session: Session, response: Response
) -> SupplierOut:
    out = SupplierOut.model_validate(dict(await _supplier(session, principal.tenant_id, supplier_id)))
    set_etag(response, out.version)
    return out


@router.patch("/{supplier_id}", summary="Change a supplier's details or QR profile, or (de)activate it")
async def patch_supplier(
    supplier_id: UUID,
    body: SupplierPatch,
    principal: SupplierWriter,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> SupplierOut:
    current = await _supplier(session, principal.tenant_id, supplier_id, lock=True)
    check_version(if_match, current["version"])
    values = provided(body, nullable={*_OPTIONAL_TEXT, *_COMMERCIAL})
    for field in _OPTIONAL_TEXT:
        if field in values and not values[field]:
            values[field] = None
    if body.qr_profile is not None:
        values["qr_profile"] = body.qr_profile.model_dump(mode="json")
    plain_json(values, ("address",))
    changes = {k: v for k, v in values.items() if current[k] != v}
    changes = as_jsonb(changes, ("qr_profile", "address"))
    if changes:
        updated = await update_row(
            session,
            "suppliers",
            principal.tenant_id,
            supplier_id,
            changes,
            actor=principal.user_id,
            taken_code=_TAKEN,
        )
        out = SupplierOut.model_validate(dict(updated))
        await emit(
            session,
            tenant_id=principal.tenant_id,
            actor=principal.user_id,
            aggregate="supplier",
            verb="updated",
            snapshot=out,
            changed=list(changes),
        )
    else:
        out = SupplierOut.model_validate(dict(current))
    set_etag(response, out.version)
    return out


@router.post("/{supplier_id}/parse", summary="Read a scanned code with this supplier's QR profile")
async def parse_scan(supplier_id: UUID, body: ParseIn, principal: Reader, session: Session) -> Parsed:
    row = await _supplier(session, principal.tenant_id, supplier_id)
    return parse(SupplierOut.model_validate(dict(row)).qr_profile, body.value)
