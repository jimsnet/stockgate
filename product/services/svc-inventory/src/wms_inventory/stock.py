"""Read APIs: balances, stock on hand, packs, ledger, reservations, in-transit stock. All limited to the
caller's facilities."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import NotFound
from wms_common.listing import Col, FilterQuery, SortQuery, filters_sql, order_sql

from .common import Catalog, LimitQuery, OffsetQuery, Page, Qty, Reader, Row, scope_sql, subtrees_sql
from .models import ItemKind, QcStatus, SupplierCodeOut

router = APIRouter(tags=["stock"])

CodeQuery = Annotated[str | None, Query(max_length=100, description="Contains-match on the stock code")]
FacilityQuery = Annotated[
    list[UUID] | None,
    Query(max_length=50, description="These facilities and everything below them (repeat the parameter)"),
]


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def _page(
    session: AsyncSession,
    select_sql: str,
    where: Sequence[str],
    params: dict[str, Any],
    *,
    order_sql: str,
    limit: int,
    offset: int,
    group_sql: str = "",
) -> tuple[int, Sequence[Row]]:
    """SQL fragments are fixed by this module; values are bound."""
    body = f"{select_sql} WHERE {' AND '.join(where)} {group_sql}"
    total = (await session.execute(text(f"SELECT count(*) FROM ({body}) q"), params)).scalar_one()  # noqa: S608
    rows = await session.execute(
        text(f"{body} ORDER BY {order_sql} LIMIT :_limit OFFSET :_offset"),  # noqa: S608
        {**params, "_limit": limit, "_offset": offset},
    )
    return int(total), rows.mappings().all()


async def _common_filters(
    session: AsyncSession,
    principal: Principal,
    where: list[str],
    params: dict[str, Any],
    *,
    alias: str,
    sku_id: UUID | None,
    facility_id: list[UUID] | None,
    store_id: UUID | None,
) -> None:
    params["t"] = principal.tenant_id
    where.append(f"{alias}.tenant_id = :t")
    where.append(scope_sql(principal, "f.path", params))
    if sku_id is not None:
        where.append(f"{alias}.sku_id = :sku")
        params["sku"] = sku_id
    if facility_id:
        if len(facility_id) == 1:
            facility = await Catalog(session, principal.tenant_id).facility(facility_id[0])
            principal.require_facility(facility.path)
        where.append(subtrees_sql("f.path", params, facility_id, "inventory.facilities"))
    if store_id is not None:
        where.append(f"{alias}.store_id = :store")
        params["store"] = store_id


_JOINS = (
    "JOIN inventory.skus k ON k.tenant_id = {a}.tenant_id AND k.id = {a}.sku_id "
    "JOIN inventory.facilities f ON f.tenant_id = {a}.tenant_id AND f.id = {a}.facility_id "
    "JOIN inventory.stores st ON st.tenant_id = {a}.tenant_id AND st.id = {a}.store_id "
)

# --- balances ----------------------------------------------------------------------------------------


class BalanceOut(BaseModel):
    sku_id: UUID
    sku_code: str
    sku_name: str
    uom_code: str
    facility_id: UUID
    facility_code: str
    facility_path: str
    store_id: UUID
    store_code: str
    on_hand: Qty
    pending_qc: Qty
    qc_failed: Qty
    reserved: Qty
    expired: Qty
    available: Qty


_PLACE = Col("concat_ws(' / ', f.code, st.code)")
_BALANCE_COLUMNS = {
    "sku": Col("concat_ws(' ', k.sku_code, k.name)"),
    "place": _PLACE,
    "on_hand": Col("b.on_hand", "number"),
    "available": Col("b.available", "number"),
    "reserved": Col("b.reserved", "number"),
    "pending_qc": Col("b.pending_qc", "number"),
    "qc_failed": Col("b.qc_failed", "number"),
    "expired": Col("b.expired", "number"),
}


@router.get("/balances", summary="Quantities per SKU and position (facility, store)")
async def list_balances(
    principal: Reader,
    session: Session,
    sku_id: UUID | None = None,
    facility_id: FacilityQuery = None,
    store_id: UUID | None = None,
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[BalanceOut]:
    params: dict[str, Any] = {}
    where = filters_sql(_BALANCE_COLUMNS, filters, params)
    await _common_filters(
        session,
        principal,
        where,
        params,
        alias="b",
        sku_id=sku_id,
        facility_id=facility_id,
        store_id=store_id,
    )
    select = (
        "SELECT b.*, k.sku_code, k.name AS sku_name, k.base_uom_code AS uom_code, "  # noqa: S608
        "f.code AS facility_code, f.path AS facility_path, st.code AS store_code "
        "FROM inventory.balances b " + _JOINS.format(a="b")
    )
    total, rows = await _page(
        session,
        select,
        where,
        params,
        order_sql=order_sql(_BALANCE_COLUMNS, sort, "k.sku_code, f.path, st.code"),
        limit=limit,
        offset=offset,
    )
    return Page[BalanceOut](
        items=[BalanceOut.model_validate(dict(r)) for r in rows], total=total, limit=limit, offset=offset
    )


# --- stock on hand (holdings with their stock items) -------------------------------------------------


class StockOut(BaseModel):
    holding_id: UUID
    stock_item_id: UUID
    kind: ItemKind
    code: str
    sku_id: UUID
    sku_code: str
    pack_id: UUID | None
    pack_code: str | None
    unit_index: int | None
    facility_id: UUID
    facility_code: str
    store_id: UUID
    store_code: str
    qc_status: QcStatus
    quantity: Qty
    reserved: Qty
    manufacture_date: date | None = None
    expiry_date: date | None
    expired: bool
    received_at: datetime
    supplier_code: str | None = None  # the batch code on the supplier's label (latest, for a topped-up lot)
    # the receipt (or production issue) that brought the stock in: the first one, for a topped-up lot
    source_type: str | None = None
    source_id: UUID | None = None
    source_number: str | None = None
    # the inspection that passed or failed this quantity (None while pending, or when no QC was needed)
    qc_document_id: UUID | None = None
    qc_number: str | None = None


# A supplier code is registered on a lot, or on the first item of a pack; every item of the pack shares it.
_SUPPLIER_CODE = (
    "LEFT JOIN LATERAL (SELECT c.code FROM inventory.supplier_codes c "
    "WHERE c.tenant_id = i.tenant_id AND (c.stock_item_id = i.id OR c.pack_id = i.pack_id) "
    "ORDER BY c.received_at DESC LIMIT 1) sc ON true "
)
# Units serialised later were created by a serialize transaction; their pack was received.
_SOURCE = (
    "LEFT JOIN inventory.transactions src ON src.tenant_id = i.tenant_id "
    "AND src.id = coalesce(p.transaction_id, i.transaction_id) "
)
_QC = (
    "LEFT JOIN LATERAL (SELECT qt.document_id, qt.document_number FROM inventory.ledger_entries qe "
    "JOIN inventory.transactions qt ON qt.tenant_id = qe.tenant_id AND qt.id = qe.transaction_id "
    "WHERE qe.tenant_id = h.tenant_id AND qe.stock_item_id = h.stock_item_id AND qe.direction = 'in' "
    "AND qe.kind IN ('qc_pass', 'qc_fail') AND qe.qc_status = h.qc_status "
    "ORDER BY qe.occurred_at DESC LIMIT 1) qc ON true "
)


_STOCK_COLUMNS = {
    "code": Col("i.code"),
    "sku": Col("k.sku_code"),
    "batch": Col("concat_ws(' ', p.code, sc.code)"),
    "place": _PLACE,
    "source": Col("src.document_number"),
    "qc": Col("h.qc_status", "exact"),
    "quantity": Col("h.quantity", "number"),
    "made": Col("i.manufacture_date", "date"),
    "expiry": Col("i.expiry_date", "date"),
    "received": Col("i.received_at", "date"),
}


@router.get("/stock", summary="Stock on hand by lot, expiry group or serial unit")
async def list_stock(
    principal: Reader,
    session: Session,
    sku_id: UUID | None = None,
    facility_id: FacilityQuery = None,
    store_id: UUID | None = None,
    pack_id: UUID | None = None,
    kind: ItemKind | None = None,
    qc_status: QcStatus | None = None,
    q: CodeQuery = None,
    expires_before: Annotated[
        date | None, Query(description="Expiry date earlier than this (near expiry)")
    ] = None,
    order: Literal["expiry", "code", "received"] = "expiry",
    sort: SortQuery = None,
    filters: FilterQuery = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[StockOut]:
    params: dict[str, Any] = {}
    where = ["h.quantity > 0", *filters_sql(_STOCK_COLUMNS, filters, params)]
    await _common_filters(
        session,
        principal,
        where,
        params,
        alias="h",
        sku_id=sku_id,
        facility_id=facility_id,
        store_id=store_id,
    )
    if pack_id is not None:
        where.append("i.pack_id = :pack")
        params["pack"] = pack_id
    if kind is not None:
        where.append("i.kind = :kind")
        params["kind"] = kind
    if qc_status is not None:
        where.append("h.qc_status = :qc")
        params["qc"] = qc_status
    if q:
        where.append("i.code ILIKE :q ESCAPE '\\'")
        params["q"] = _like(q)
    if expires_before is not None:
        where.append("i.expiry_date < :before")
        params["before"] = expires_before
    select = (
        "SELECT h.id AS holding_id, h.stock_item_id, i.kind, i.code, h.sku_id, k.sku_code, i.pack_id, "
        "p.code AS pack_code, i.unit_index, h.facility_id, f.code AS facility_code, h.store_id, "
        "st.code AS store_code, h.qc_status, h.quantity, h.reserved, i.manufacture_date, i.expiry_date, "
        "coalesce(i.expiry_date < current_date, false) AS expired, i.received_at, sc.code AS supplier_code, "
        "src.document_type AS source_type, src.document_id AS source_id, "
        "src.document_number AS source_number, qc.document_id AS qc_document_id, "
        "qc.document_number AS qc_number "
        "FROM inventory.holdings h "
        "JOIN inventory.stock_items i ON i.tenant_id = h.tenant_id AND i.id = h.stock_item_id "
        "LEFT JOIN inventory.packs p ON p.tenant_id = i.tenant_id AND p.id = i.pack_id "
        + _SUPPLIER_CODE
        + _SOURCE
        + _QC
        + _JOINS.format(a="h")
    )
    orders = {
        "expiry": "i.expiry_date ASC NULLS LAST, i.code, h.id",
        "code": "i.code, h.id",
        "received": "i.received_at, i.code, h.id",
    }
    total, rows = await _page(
        session,
        select,
        where,
        params,
        order_sql=order_sql(_STOCK_COLUMNS, sort, orders[order]),
        limit=limit,
        offset=offset,
    )
    return Page[StockOut](
        items=[StockOut.model_validate(dict(r)) for r in rows], total=total, limit=limit, offset=offset
    )


# --- packs -----------------------------------------------------------------------------------------


class PackOut(BaseModel):
    id: UUID
    code: str
    sku_id: UUID
    sku_code: str
    received_quantity: Qty
    received_at: datetime
    quantity_remaining: Qty
    expiry_summary: Literal["uniform", "mixed", "none"]
    earliest_expiry: date | None
    distinct_expiries: int


class PackDetail(PackOut):
    contents: list[StockOut]


# Quantity and expiry of a pack are derived from what is still in it (in the caller's facilities).
_PACKS = (
    "SELECT p.id, p.code, p.sku_id, k.sku_code, p.received_quantity, p.received_at, "
    "coalesce(sum(h.quantity), 0) AS quantity_remaining, "
    "min(i.expiry_date) FILTER (WHERE h.quantity > 0) AS earliest_expiry, "
    "count(DISTINCT i.expiry_date) FILTER (WHERE h.quantity > 0) AS distinct_expiries "
    "FROM inventory.packs p "
    "JOIN inventory.skus k ON k.tenant_id = p.tenant_id AND k.id = p.sku_id "
    "JOIN inventory.stock_items i ON i.tenant_id = p.tenant_id AND i.pack_id = p.id "
    "JOIN inventory.holdings h ON h.tenant_id = i.tenant_id AND h.stock_item_id = i.id AND h.quantity > 0 "
    "JOIN inventory.facilities f ON f.tenant_id = h.tenant_id AND f.id = h.facility_id "
)
_PACK_GROUP = "GROUP BY p.id, p.code, p.sku_id, k.sku_code, p.received_quantity, p.received_at"


def _pack(row: Row) -> dict[str, Any]:
    distinct = int(row["distinct_expiries"])
    summary = "none" if distinct == 0 else "uniform" if distinct == 1 else "mixed"
    return {**row, "distinct_expiries": distinct, "expiry_summary": summary}


@router.get("/packs", summary="Packs with stock left; quantity and expiry derived from their contents")
async def list_packs(
    principal: Reader,
    session: Session,
    sku_id: UUID | None = None,
    facility_id: FacilityQuery = None,
    q: Annotated[str | None, Query(max_length=100, description="Contains-match on the pack code")] = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[PackOut]:
    where: list[str] = []
    params: dict[str, Any] = {}
    await _common_filters(
        session, principal, where, params, alias="p", sku_id=sku_id, facility_id=facility_id, store_id=None
    )
    if q:
        where.append("p.code ILIKE :q ESCAPE '\\'")
        params["q"] = _like(q)
    total, rows = await _page(
        session,
        _PACKS,
        where,
        params,
        order_sql="p.received_at DESC, p.code",
        limit=limit,
        offset=offset,
        group_sql=_PACK_GROUP,
    )
    return Page[PackOut](
        items=[PackOut.model_validate(_pack(r)) for r in rows], total=total, limit=limit, offset=offset
    )


@router.get("/packs/{pack_id}", summary="A pack with its expiry groups or units")
async def get_pack(pack_id: UUID, principal: Reader, session: Session) -> PackDetail:
    params: dict[str, Any] = {"t": principal.tenant_id, "id": pack_id}
    where = ["p.tenant_id = :t", "p.id = :id", scope_sql(principal, "f.path", params)]
    row = (
        (await session.execute(text(f"{_PACKS} WHERE {' AND '.join(where)} {_PACK_GROUP}"), params))  # noqa: S608
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise NotFound("Pack not found", code="PACK_NOT_FOUND")
    contents = await list_stock(principal, session, pack_id=pack_id, order="code", limit=200, offset=0)
    return PackDetail.model_validate({**_pack(row), "contents": contents.items})


# --- supplier codes --------------------------------------------------------------------------------


@router.get(
    "/supplier-codes",
    summary="Where a supplier's code (or a scanned text) was received before, newest first",
    description="Receiving checks this before posting, so it covers every facility of the tenant: a code "
    "received anywhere is a repeat.",
)
async def list_supplier_codes(
    principal: Reader,
    session: Session,
    supplier_id: UUID | None = None,
    code: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    raw: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[SupplierCodeOut]:
    where = ["c.tenant_id = :t"]
    params: dict[str, Any] = {"t": principal.tenant_id}
    for column, value in (("supplier_id", supplier_id), ("code", code), ("raw", raw)):
        if value is not None:
            where.append(f"c.{column} = :{column}")
            params[column] = value
    select = (
        "SELECT c.*, p.code AS pack_code, i.code AS stock_item_code FROM inventory.supplier_codes c "
        "JOIN inventory.stock_items i ON i.tenant_id = c.tenant_id AND i.id = c.stock_item_id "
        "LEFT JOIN inventory.packs p ON p.tenant_id = c.tenant_id AND p.id = c.pack_id"
    )
    total, rows = await _page(
        session, select, where, params, order_sql="c.received_at DESC, c.id", limit=limit, offset=offset
    )
    items = [SupplierCodeOut.model_validate(dict(r)) for r in rows]
    return Page[SupplierCodeOut](items=items, total=total, limit=limit, offset=offset)


# --- ledger ----------------------------------------------------------------------------------------


class LedgerOut(BaseModel):
    id: UUID
    transaction_id: UUID
    occurred_at: datetime
    kind: str
    direction: Literal["in", "out"]
    quantity: Qty
    qc_status: QcStatus
    sku_id: UUID
    sku_code: str
    stock_item_id: UUID
    code: str
    facility_id: UUID
    facility_code: str
    store_id: UUID
    store_code: str
    document_type: str | None
    document_id: UUID | None
    document_number: str | None = None
    actor: str


@router.get("/ledger", summary="Stock movements, newest first")
async def list_ledger(
    principal: Reader,
    session: Session,
    sku_id: UUID | None = None,
    facility_id: FacilityQuery = None,
    store_id: UUID | None = None,
    stock_item_id: UUID | None = None,
    transaction_id: UUID | None = None,
    document_id: UUID | None = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[LedgerOut]:
    where: list[str] = []
    params: dict[str, Any] = {}
    await _common_filters(
        session,
        principal,
        where,
        params,
        alias="e",
        sku_id=sku_id,
        facility_id=facility_id,
        store_id=store_id,
    )
    for column, value in (
        ("stock_item_id", stock_item_id),
        ("transaction_id", transaction_id),
        ("document_id", document_id),
    ):
        if value is not None:
            where.append(f"e.{column} = :{column}")
            params[column] = value
    select = (
        "SELECT e.*, k.sku_code, i.code, f.code AS facility_code, st.code AS store_code, "  # noqa: S608
        "tx.document_number FROM inventory.ledger_entries e "
        "JOIN inventory.stock_items i ON i.tenant_id = e.tenant_id AND i.id = e.stock_item_id "
        "JOIN inventory.transactions tx ON tx.tenant_id = e.tenant_id AND tx.id = e.transaction_id "
        + _JOINS.format(a="e")
    )
    total, rows = await _page(
        session,
        select,
        where,
        params,
        order_sql="e.occurred_at DESC, e.direction, e.id",
        limit=limit,
        offset=offset,
    )
    return Page[LedgerOut](
        items=[LedgerOut.model_validate(dict(r)) for r in rows], total=total, limit=limit, offset=offset
    )


# --- reservations ------------------------------------------------------------------------------------


class ReservationRow(BaseModel):
    id: UUID
    stock_item_id: UUID
    code: str
    sku_id: UUID
    sku_code: str
    facility_id: UUID
    facility_code: str
    store_id: UUID
    store_code: str
    quantity: Qty
    open_quantity: Qty
    status: Literal["active", "released", "consumed"]
    document_type: str
    document_id: UUID
    expiry_date: date | None
    created_at: datetime
    closed_at: datetime | None


@router.get("/reservations", summary="Reservations, e.g. of one document")
async def list_reservations(
    principal: Reader,
    session: Session,
    document_type: Annotated[str | None, Query(max_length=40)] = None,
    document_id: UUID | None = None,
    sku_id: UUID | None = None,
    status: Literal["active", "released", "consumed"] | None = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[ReservationRow]:
    where: list[str] = []
    params: dict[str, Any] = {}
    await _common_filters(
        session, principal, where, params, alias="r", sku_id=sku_id, facility_id=None, store_id=None
    )
    for column, value in (("document_type", document_type), ("document_id", document_id), ("status", status)):
        if value is not None:
            where.append(f"r.{column} = :{column}")
            params[column] = value
    select = (
        "SELECT r.*, i.code, i.expiry_date, k.sku_code, f.code AS facility_code, st.code AS store_code "
        "FROM inventory.reservations r "
        "JOIN inventory.stock_items i ON i.tenant_id = r.tenant_id AND i.id = r.stock_item_id "
        + _JOINS.format(a="r")
    )
    total, rows = await _page(
        session, select, where, params, order_sql="r.created_at, r.id", limit=limit, offset=offset
    )
    return Page[ReservationRow](
        items=[ReservationRow.model_validate(dict(r)) for r in rows], total=total, limit=limit, offset=offset
    )


# --- in transit ----------------------------------------------------------------------------------------


class TransitRow(BaseModel):
    id: UUID
    stock_item_id: UUID
    code: str
    sku_id: UUID
    sku_code: str
    qc_status: QcStatus
    quantity: Qty
    from_facility_id: UUID
    from_facility_code: str
    from_store_id: UUID
    from_store_code: str
    to_facility_id: UUID
    to_facility_code: str
    to_store_id: UUID
    to_store_code: str
    document_type: str
    document_id: UUID
    status: Literal["in_transit", "received"]
    expiry_date: date | None
    shipped_at: datetime
    received_at: datetime | None


@router.get("/transit", summary="Stock shipped by a transfer and not yet (or already) received")
async def list_transit(
    principal: Reader,
    session: Session,
    document_type: Annotated[str | None, Query(max_length=40)] = None,
    document_id: UUID | None = None,
    sku_id: UUID | None = None,
    status: Literal["in_transit", "received"] | None = "in_transit",
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[TransitRow]:
    params: dict[str, Any] = {"t": principal.tenant_id}
    # visible when either end of the transfer is in the caller's scope
    where = [
        "x.tenant_id = :t",
        f"({scope_sql(principal, 'ff.path', params)} OR {scope_sql(principal, 'tf.path', params)})",
    ]
    for column, value in (
        ("document_type", document_type),
        ("document_id", document_id),
        ("sku_id", sku_id),
        ("status", status),
    ):
        if value is not None:
            where.append(f"x.{column} = :{column}")
            params[column] = value
    select = (
        "SELECT x.*, i.code, i.expiry_date, k.sku_code, ff.code AS from_facility_code, "
        "fs.code AS from_store_code, tf.code AS to_facility_code, ts.code AS to_store_code "
        "FROM inventory.transit x "
        "JOIN inventory.stock_items i ON i.tenant_id = x.tenant_id AND i.id = x.stock_item_id "
        "JOIN inventory.skus k ON k.tenant_id = x.tenant_id AND k.id = x.sku_id "
        "JOIN inventory.facilities ff ON ff.tenant_id = x.tenant_id AND ff.id = x.from_facility_id "
        "JOIN inventory.stores fs ON fs.tenant_id = x.tenant_id AND fs.id = x.from_store_id "
        "JOIN inventory.facilities tf ON tf.tenant_id = x.tenant_id AND tf.id = x.to_facility_id "
        "JOIN inventory.stores ts ON ts.tenant_id = x.tenant_id AND ts.id = x.to_store_id"
    )
    total, rows = await _page(
        session, select, where, params, order_sql="x.shipped_at, i.code, x.id", limit=limit, offset=offset
    )
    return Page[TransitRow](
        items=[TransitRow.model_validate(dict(r)) for r in rows], total=total, limit=limit, offset=offset
    )
