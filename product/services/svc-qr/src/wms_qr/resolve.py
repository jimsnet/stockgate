"""Resolve a scanned value (P-Q01): what it is, where its stock is, and what the caller can do with it.

Stock positions are limited to the caller's facility scopes. The actions offered are the ones the caller's
roles allow and the stock's state makes possible; the scan endpoints in workflow check everything again,
so an offered action is a hint for the scanner screen, never a permission.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import RowMapping, text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import Conflict, NotFound, ProblemError

from .common import OPERATE_ROLES, QC_ROLES, Qty, Reader, Scanned, Target, parse

router = APIRouter(tags=["resolve"])

Kind = Literal["pack", "lot", "expiry_group", "serial_item", "sku", "facility", "store"]
ActionName = Literal["qc", "pick", "transfer_add", "transfer_confirm", "print_label"]
MAX_CONTENTS = 500
_PICKABLE = ("approved", "partially_fulfilled")


class SkuInfo(BaseModel):
    id: UUID
    code: str
    name: str
    tracking_mode: str
    uom: str


class Position(BaseModel):
    facility_id: UUID
    facility_code: str
    store_id: UUID
    store_code: str
    qc_status: str
    quantity: Qty
    reserved: Qty


class ContentItem(BaseModel):
    code: str
    kind: str
    unit_index: int | None
    expiry_date: date | None
    quantity: Qty  # in the caller's scope, any QC status


class OpenDocument(BaseModel):
    relation: Literal["reserved", "in_transit"]
    document_type: str
    document_id: UUID
    number: str | None  # None until workflow's status event has arrived
    status: str | None
    quantity: Qty


class Action(BaseModel):
    action: ActionName
    document_id: UUID | None = None
    number: str | None = None
    stock_item_id: UUID | None = None
    sku_id: UUID | None = None
    facility_id: UUID | None = None
    store_id: UUID | None = None
    qc_status: str | None = None
    quantity: Qty | None = None


class Resolved(BaseModel):
    value: str
    target: Target
    kind: Kind
    code: str
    id: UUID
    name: str | None  # facility or store name; the SKU's name is in ``sku``
    sku: SkuInfo | None
    pack_code: str | None
    unit_index: int | None
    expiry_date: date | None
    contents: list[ContentItem]  # a pack's items (first MAX_CONTENTS)
    positions: list[Position]
    documents: list[OpenDocument]
    actions: list[Action]
    supplier_code: str | None = None  # set when the scan was a supplier's label


# --- lookups -------------------------------------------------------------------------------------------


async def _one(session: AsyncSession, sql: str, params: dict[str, Any]) -> RowMapping | None:
    return (await session.execute(text(sql), params)).mappings().first()


async def _by_code(session: AsyncSession, sql: str, tenant: UUID, code: str) -> RowMapping | None:
    """Exact match first; codes are printed upper-case, so a typed lower-case code also matches."""
    row = await _one(session, sql, {"t": tenant, "c": code})
    if row is None and code.upper() != code:
        row = await _one(session, sql, {"t": tenant, "c": code.upper()})
    return row


async def _sku(session: AsyncSession, tenant: UUID, sku_id: UUID) -> SkuInfo | None:
    row = await _one(
        session, "SELECT * FROM qr.skus WHERE tenant_id = :t AND id = :i", {"t": tenant, "i": sku_id}
    )
    if row is None:
        return None
    return SkuInfo(
        id=row["id"],
        code=row["sku_code"],
        name=row["name"],
        tracking_mode=row["tracking_mode"],
        uom=row["base_uom_code"],
    )


def _visible(principal: Principal, path: str | None) -> bool:
    if principal.scopes.unrestricted:
        return True
    return path is not None and principal.can_access_facility(path)


async def _positions(
    session: AsyncSession, principal: Principal, items: list[UUID]
) -> tuple[list[Position], dict[UUID, Decimal]]:
    """Visible quantities per position and status, and the visible quantity per stock item."""
    if not items:
        return [], {}
    t = principal.tenant_id
    rows = (
        await session.execute(
            text(
                "SELECT h.stock_item_id, h.facility_id, f.code AS facility_code, f.path, h.store_id, "
                "s.code AS store_code, h.qc_status, h.quantity FROM qr.holdings h "
                "LEFT JOIN qr.facilities f ON f.tenant_id = h.tenant_id AND f.id = h.facility_id "
                "LEFT JOIN qr.stores s ON s.tenant_id = h.tenant_id AND s.id = h.store_id "
                "WHERE h.tenant_id = :t AND h.stock_item_id = ANY(:items) AND h.quantity > 0"
            ),
            {"t": t, "items": items},
        )
    ).mappings()
    reserved_rows = await session.execute(
        text(
            "SELECT facility_id, store_id, sum(open_quantity) AS q FROM qr.reservations "
            "WHERE tenant_id = :t AND stock_item_id = ANY(:items) AND status = 'active' "
            "GROUP BY facility_id, store_id"
        ),
        {"t": t, "items": items},
    )
    reserved = {(r.facility_id, r.store_id): Decimal(r.q) for r in reserved_rows}
    totals: dict[tuple[Any, ...], Decimal] = defaultdict(Decimal)
    codes: dict[tuple[Any, ...], tuple[str, str]] = {}
    per_item: dict[UUID, Decimal] = defaultdict(Decimal)
    for r in rows:
        if not _visible(principal, r["path"]):
            continue
        key = (r["facility_id"], r["store_id"], r["qc_status"])
        totals[key] += Decimal(r["quantity"])
        codes[key] = (r["facility_code"] or "?", r["store_code"] or "?")
        per_item[r["stock_item_id"]] += Decimal(r["quantity"])
    positions = [
        Position(
            facility_id=f,
            facility_code=codes[(f, s, q)][0],
            store_id=s,
            store_code=codes[(f, s, q)][1],
            qc_status=q,
            quantity=quantity,
            reserved=reserved.get((f, s), Decimal(0)) if q == "passed" else 0,
        )
        for (f, s, q), quantity in sorted(totals.items(), key=lambda kv: (codes[kv[0]], kv[0][2]))
    ]
    return positions, per_item


async def _documents(session: AsyncSession, principal: Principal, items: list[UUID]) -> list[OpenDocument]:
    if not items:
        return []
    params = {"t": principal.tenant_id, "items": items}
    reserved = await session.execute(
        text(
            "SELECT r.document_type, r.document_id, d.number, d.status, f.path, sum(r.open_quantity) AS q "
            "FROM qr.reservations r "
            "LEFT JOIN qr.documents d ON d.tenant_id = r.tenant_id AND d.id = r.document_id "
            "LEFT JOIN qr.facilities f ON f.tenant_id = r.tenant_id AND f.id = r.facility_id "
            "WHERE r.tenant_id = :t AND r.stock_item_id = ANY(:items) AND r.status = 'active' "
            "GROUP BY r.document_type, r.document_id, d.number, d.status, f.path ORDER BY d.number"
        ),
        params,
    )
    moving = await session.execute(
        text(
            "SELECT x.document_id, d.number, d.status, ff.path AS from_path, tf.path AS to_path, "
            "sum(x.quantity) AS q FROM qr.transit x "
            "LEFT JOIN qr.documents d ON d.tenant_id = x.tenant_id AND d.id = x.document_id "
            "LEFT JOIN qr.facilities ff ON ff.tenant_id = x.tenant_id AND ff.id = x.from_facility_id "
            "LEFT JOIN qr.facilities tf ON tf.tenant_id = x.tenant_id AND tf.id = x.to_facility_id "
            "WHERE x.tenant_id = :t AND x.stock_item_id = ANY(:items) AND x.status = 'in_transit' "
            "GROUP BY x.document_id, d.number, d.status, ff.path, tf.path ORDER BY d.number"
        ),
        params,
    )
    documents = [
        OpenDocument(
            relation="reserved",
            document_type=r.document_type,
            document_id=r.document_id,
            number=r.number,
            status=r.status,
            quantity=Decimal(r.q),
        )
        for r in reserved
        if _visible(principal, r.path)
    ]
    documents += [
        OpenDocument(
            relation="in_transit",
            document_type="transfer",
            document_id=r.document_id,
            number=r.number,
            status=r.status,
            quantity=Decimal(r.q),
        )
        for r in moving
        if _visible(principal, r.from_path) or _visible(principal, r.to_path)
    ]
    return documents


def _actions(
    principal: Principal,
    kind: Kind,
    item_id: UUID | None,
    sku_id: UUID | None,
    positions: list[Position],
    documents: list[OpenDocument],
) -> list[Action]:
    operate, inspect = principal.has_any_role(*OPERATE_ROLES), principal.has_any_role(*QC_ROLES)
    actions: list[Action] = []
    if inspect and any(p.qc_status == "pending" for p in positions):
        actions.append(Action(action="qc"))
    if operate:
        for d in documents:
            if d.relation == "reserved" and d.document_type == "stock_issue" and d.status in _PICKABLE:
                actions.append(
                    Action(action="pick", document_id=d.document_id, number=d.number, quantity=d.quantity)
                )
            if d.relation == "in_transit" and d.status == "in_transit":
                actions.append(
                    Action(
                        action="transfer_confirm",
                        document_id=d.document_id,
                        number=d.number,
                        quantity=d.quantity,
                    )
                )
        if kind != "pack" and item_id is not None:
            for p in positions:
                free = Decimal(p.quantity) - Decimal(p.reserved)
                if free > 0:
                    actions.append(
                        Action(
                            action="transfer_add",
                            stock_item_id=item_id,
                            sku_id=sku_id,
                            facility_id=p.facility_id,
                            store_id=p.store_id,
                            qc_status=p.qc_status,
                            quantity=free,
                        )
                    )
        actions.append(Action(action="print_label"))
    return actions


async def _stock(
    session: AsyncSession, principal: Principal, value: str, row: RowMapping, light: bool
) -> Resolved:
    t = principal.tenant_id
    kind: Kind = row["kind"]
    contents: list[ContentItem] = []
    children_rows: list[RowMapping] = []
    items: list[UUID] = []
    if not light and kind == "pack":
        children = (
            await session.execute(
                text(
                    "SELECT * FROM qr.stock_codes WHERE tenant_id = :t AND pack_id = :p "
                    "ORDER BY unit_index NULLS LAST, code"
                ),
                {"t": t, "p": row["target_id"]},
            )
        ).mappings()
        children_rows = list(children)
        items = [c["target_id"] for c in children_rows]
    elif not light:
        items = [row["target_id"]]
    positions, per_item = await _positions(session, principal, items)
    documents = await _documents(session, principal, items)
    for c in children_rows[:MAX_CONTENTS]:
        contents.append(
            ContentItem(
                code=c["code"],
                kind=c["kind"],
                unit_index=c["unit_index"],
                expiry_date=c["expiry_date"],
                quantity=per_item.get(c["target_id"], Decimal(0)),
            )
        )
    pack_code = None
    if row["pack_id"] is not None:
        pack = await _one(
            session,
            "SELECT code FROM qr.stock_codes WHERE tenant_id = :t AND target_id = :p AND kind = 'pack'",
            {"t": t, "p": row["pack_id"]},
        )
        pack_code = pack["code"] if pack else None
    item_id = None if kind == "pack" else row["target_id"]
    return Resolved(
        value=value,
        target="item",
        kind=kind,
        code=row["code"],
        id=row["target_id"],
        name=None,
        sku=await _sku(session, t, row["sku_id"]),
        pack_code=pack_code,
        unit_index=row["unit_index"],
        expiry_date=row["expiry_date"],
        contents=contents,
        positions=positions,
        documents=documents,
        actions=_actions(principal, kind, item_id, row["sku_id"], positions, documents),
    )


async def _sku_resolved(
    session: AsyncSession, principal: Principal, value: str, row: RowMapping, light: bool
) -> Resolved:
    positions: list[Position] = []
    if not light:
        items = [
            r.target_id
            for r in await session.execute(
                text(
                    "SELECT target_id FROM qr.stock_codes "
                    "WHERE tenant_id = :t AND sku_id = :s AND kind <> 'pack'"
                ),
                {"t": principal.tenant_id, "s": row["id"]},
            )
        ]
        positions, _ = await _positions(session, principal, items)
    return Resolved(
        value=value,
        target="sku",
        kind="sku",
        code=row["sku_code"],
        id=row["id"],
        name=None,
        sku=await _sku(session, principal.tenant_id, row["id"]),
        pack_code=None,
        unit_index=None,
        expiry_date=None,
        contents=[],
        positions=positions,
        documents=[],
        actions=_actions(principal, "sku", None, row["id"], [], []),
    )


def _place(value: str, target: Target, kind: Kind, principal: Principal, row: RowMapping) -> Resolved:
    return Resolved(
        value=value,
        target=target,
        kind=kind,
        code=row["code"],
        id=row["id"],
        name=row["name"],
        sku=None,
        pack_code=None,
        unit_index=None,
        expiry_date=None,
        contents=[],
        positions=[],
        documents=[],
        actions=_actions(principal, kind, None, None, [], []),
    )


_SQL = {
    "item": "SELECT * FROM qr.stock_codes WHERE tenant_id = :t AND code = :c",
    "sku": "SELECT * FROM qr.skus WHERE tenant_id = :t AND sku_code = :c",
    "facility": "SELECT * FROM qr.facilities WHERE tenant_id = :t AND code = :c",
    "store": "SELECT * FROM qr.stores WHERE tenant_id = :t AND code = :c",
}


async def lookup(
    session: AsyncSession, principal: Principal, value: str, scanned: Scanned, *, light: bool = False
) -> Resolved | None:
    """``light``: identity only (no positions, documents, pack contents or actions), e.g. for labels."""
    targets: tuple[Target, ...] = (
        (scanned.target,) if scanned.target else ("item", "sku", "facility", "store")
    )
    for target in targets:
        row = await _by_code(session, _SQL[target], principal.tenant_id, scanned.code)
        if row is None:
            continue
        if target == "item":
            return await _stock(session, principal, value, row, light)
        if target == "sku":
            return await _sku_resolved(session, principal, value, row, light)
        return _place(value, target, target, principal, row)
    return None


async def _by_supplier_code(session: AsyncSession, principal: Principal, value: str) -> Resolved | None:
    """A supplier's label, matched by the exact scanned text or by the code read from it on receipt."""
    text_value = value.strip()
    params = {"t": principal.tenant_id, "v": text_value}
    matches = (
        await session.execute(
            text(
                "SELECT DISTINCT ON (c.target_id) c.target_id, c.code AS supplier_code, s.code, "
                "c.received_at FROM qr.supplier_codes c "
                "JOIN qr.stock_codes s ON s.tenant_id = c.tenant_id AND s.target_id = c.target_id "
                "WHERE c.tenant_id = :t AND (c.raw = :v OR c.code = :v) "
                "ORDER BY c.target_id, c.received_at DESC"
            ),
            params,
        )
    ).all()
    if not matches:
        return None
    if len(matches) > 1:
        candidates = sorted(matches, key=lambda m: m.received_at, reverse=True)
        raise Conflict(
            "This supplier code was received more than once; scan our label or choose one",
            code="AMBIGUOUS_SUPPLIER_CODE",
            extras={
                "candidates": [{"code": m.code, "received_at": m.received_at.isoformat()} for m in candidates]
            },
        )
    [match] = matches
    row = await _one(
        session,
        "SELECT * FROM qr.stock_codes WHERE tenant_id = :t AND code = :c",
        {"t": principal.tenant_id, "c": match.code},
    )
    assert row is not None
    found = await _stock(session, principal, value, row, light=False)
    found.supplier_code = match.supplier_code
    return found


@router.get(
    "/resolve",
    summary="What a scanned value is, where its stock is and what can be done with it",
    description="Our own codes are tried first, then the codes on suppliers' labels recorded at receipt.",
)
async def resolve(
    principal: Reader,
    session: Session,
    value: Annotated[str, Query(min_length=1, max_length=512, description="The scanned text")],
) -> Resolved:
    scanned = parse(value)
    found = await lookup(session, principal, value, scanned) if scanned is not None else None
    if found is None:
        found = await _by_supplier_code(session, principal, value)
    if found is not None:
        return found
    if scanned is None:
        raise ProblemError("This is not a code this system printed or knows", status=422, code="INVALID_CODE")
    raise NotFound("Nothing is known by this code", code="CODE_NOT_FOUND", extras={"code": scanned.code})
