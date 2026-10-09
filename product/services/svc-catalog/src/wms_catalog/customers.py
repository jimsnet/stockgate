"""Customers: who buys finished and semi-finished products (orders and invoices live in svc-commerce).

Sales and accounts maintain customers, as do administrators and supervisors. The shipping address decides
the place of supply (and so which taxes apply); without one the billing address is used.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.context import Session
from wms_common.errors import NotFound
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql

from .common import (
    CustomerWriter,
    IfMatch,
    Reader,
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
from .models import CustomerCreate, CustomerOut, CustomerPatch

router = APIRouter(prefix="/customers", tags=["customers"])

_SELECT = "SELECT * FROM catalog.customers"
_TAKEN = "CUSTOMER_CODE_TAKEN"
_OPTIONAL_TEXT = ("contact_name", "email", "phone", "notes")
_NULLABLE = (
    *_OPTIONAL_TEXT,
    "tax_id",
    "billing_address",
    "shipping_address",
    "currency",
    "payment_terms_days",
    "credit_limit",
)
_ADDRESSES = ("billing_address", "shipping_address")
_COLUMNS = {
    "code": Col("code"),
    "name": Col("name"),
    "contact": Col("concat_ws(' ', contact_name, email, phone)"),
    "tax_id": Col("tax_id"),
    "region": Col("coalesce(shipping_address, billing_address) ->> 'region'", "exact"),
    "status": Col("status", "exact"),
}


def _not_found() -> NotFound:
    return NotFound("Customer not found", code="CUSTOMER_NOT_FOUND")


async def _customer(session: AsyncSession, tenant_id: UUID, customer_id: UUID, *, lock: bool = False) -> Any:
    row = await fetch_row(session, "customers", tenant_id, customer_id, lock=lock)
    if row is None:
        raise _not_found()
    return row


@router.get("", summary="List customers")
async def list_customers(
    principal: Reader,
    session: Session,
    q: TextQuery = None,
    status: StatusQuery = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[CustomerOut]:
    params: dict[str, Any] = {"tenant": principal.tenant_id}
    where = ["tenant_id = :tenant", *filters_sql(_COLUMNS, filters, params)]
    if q:
        where.append(
            "(code ILIKE :q ESCAPE '\\' OR name ILIKE :q ESCAPE '\\' OR tax_id ILIKE :q ESCAPE '\\')"
        )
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
    items = [CustomerOut.model_validate(dict(r)) for r in rows]
    return Page[CustomerOut](items=items, total=total, limit=limit, offset=offset)


@router.post("", status_code=201, summary="Create a customer")
async def create_customer(
    body: CustomerCreate, principal: CustomerWriter, session: Session, request: Request, response: Response
) -> CustomerOut:
    values: dict[str, Any] = {
        "id": new_id(),
        "tenant_id": principal.tenant_id,
        "code": body.code,
        "name": body.name,
    }
    for field in _NULLABLE:
        values[field] = getattr(body, field)
    for field in _OPTIONAL_TEXT:
        values[field] = values[field] or None
    plain_json(values, _ADDRESSES)
    row = await insert_row(
        session, "customers", as_jsonb(values, _ADDRESSES), actor=principal.user_id, taken_code=_TAKEN
    )
    out = CustomerOut.model_validate(dict(row))
    await emit(
        session,
        tenant_id=principal.tenant_id,
        actor=principal.user_id,
        aggregate="customer",
        verb="created",
        snapshot=out,
    )
    set_created(request, response, out.id, out.version)
    return out


@router.get("/{customer_id}", summary="Get a customer")
async def get_customer(
    customer_id: UUID, principal: Reader, session: Session, response: Response
) -> CustomerOut:
    out = CustomerOut.model_validate(dict(await _customer(session, principal.tenant_id, customer_id)))
    set_etag(response, out.version)
    return out


@router.patch("/{customer_id}", summary="Change a customer's details, or (de)activate it")
async def patch_customer(
    customer_id: UUID,
    body: CustomerPatch,
    principal: CustomerWriter,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> CustomerOut:
    current = await _customer(session, principal.tenant_id, customer_id, lock=True)
    check_version(if_match, current["version"])
    values = provided(body, nullable=set(_NULLABLE))
    for field in _OPTIONAL_TEXT:
        if field in values and not values[field]:
            values[field] = None
    plain_json(values, _ADDRESSES)
    changes = {k: v for k, v in values.items() if current[k] != v}
    if changes:
        updated = await update_row(
            session,
            "customers",
            principal.tenant_id,
            customer_id,
            as_jsonb(changes, _ADDRESSES),
            actor=principal.user_id,
            taken_code=_TAKEN,
        )
        out = CustomerOut.model_validate(dict(updated))
        await emit(
            session,
            tenant_id=principal.tenant_id,
            actor=principal.user_id,
            aggregate="customer",
            verb="updated",
            snapshot=out,
            changed=list(changes),
        )
    else:
        out = CustomerOut.model_validate(dict(current))
    set_etag(response, out.version)
    return out
