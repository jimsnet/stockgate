"""Traceability: where a batch came from, what happened to it, what it went into and what went into it.

Everything is read from the ledger. Stock comes in by a ``receipt`` (from a supplier) or ``production`` (made
by a stock issue that names a product); a production issue also consumed its materials, so

* backwards, a batch made by issue X was made from what X consumed (and so on, down to supplier receipts);
* forwards, a batch consumed by issue X went into what X produced (and so on, up to finished products).

Each transaction carries the number of its document (RC-…, QC-…, IS-…, TR-…) as workflow sent it.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import Session
from wms_common.errors import NotFound

from .common import LimitQuery, OffsetQuery, Page, Qty, Reader, Row, scope_sql
from .models import ItemKind, QcStatus

router = APIRouter(tags=["trace"])

MAX_DEPTH = 10  # levels of production followed each way
MAX_NODES = 500  # batches listed each way; the rest is cut off (``truncated``)


class Origin(BaseModel):
    """A receipt or production run that brought (part of) the batch in."""

    kind: Literal["receipt", "production"]
    document_type: str | None
    document_id: UUID | None
    document_number: str | None
    quantity: Qty
    occurred_at: datetime


class TraceItem(BaseModel):
    stock_item_id: UUID
    kind: ItemKind
    code: str
    sku_id: UUID
    sku_code: str
    sku_name: str
    uom_code: str
    pack_id: UUID | None
    pack_code: str | None
    manufacture_date: date | None
    expiry_date: date | None
    origins: list[Origin]


class DocumentRef(BaseModel):
    document_type: str | None
    document_id: UUID | None
    document_number: str | None


class InputNode(BaseModel):
    """A batch that went into the batch above it, through ``document`` (the production issue)."""

    item: TraceItem
    document: DocumentRef
    quantity: Qty  # consumed
    inputs: list[InputNode]


class OutputNode(BaseModel):
    """A batch made by the issue above it."""

    item: TraceItem
    quantity: Qty  # produced
    used_in: list[UseNode]


class UseNode(BaseModel):
    """An issue that consumed the batch above it, and what that issue produced (nothing, for plain use)."""

    document: DocumentRef
    quantity: Qty  # consumed
    occurred_at: datetime
    outputs: list[OutputNode]


class TraceEvent(BaseModel):
    occurred_at: datetime
    kind: str
    direction: Literal["in", "out"]
    quantity: Qty
    qc_status: QcStatus
    facility_id: UUID
    facility_code: str
    store_code: str
    document_type: str | None
    document_id: UUID | None
    document_number: str | None
    actor: str


class OnHand(BaseModel):
    facility_id: UUID
    facility_code: str
    store_code: str
    qc_status: QcStatus
    quantity: Qty


class Delivery(BaseModel):
    """Stock of the batch, or of something made from it, dispatched to a customer."""

    stock_item_id: UUID
    code: str
    sku_code: str
    customer_id: UUID
    customer_code: str
    customer_name: str
    customer_order_id: UUID | None
    customer_order_number: str | None
    document_id: UUID
    document_number: str | None
    quantity: Qty
    dispatched_at: datetime


class TraceOut(BaseModel):
    item: TraceItem
    on_hand: list[OnHand]
    events: list[TraceEvent]  # oldest first
    inputs: list[InputNode]
    used_in: list[UseNode]
    delivered_to: list[Delivery] = []  # newest first
    truncated: bool  # the chain is longer than what is listed


class StockItemOut(BaseModel):
    stock_item_id: UUID
    kind: ItemKind
    code: str
    sku_id: UUID
    sku_code: str
    sku_name: str
    uom_code: str
    pack_id: UUID | None
    pack_code: str | None
    unit_index: int | None
    expiry_date: date | None
    # brought in by the document asked for (``document_id``), else by all receipts and production
    received: Qty
    on_hand: Qty
    on_hand_pending: Qty
    on_hand_failed: Qty
    source_type: str | None
    source_id: UUID | None
    source_number: str | None


OutputNode.model_rebuild()
InputNode.model_rebuild()


# --- reading the ledger ------------------------------------------------------------------------------

_ENTRY = (
    "SELECT e.stock_item_id, e.transaction_id, e.kind, e.direction, e.quantity, e.occurred_at, "
    "e.document_type, e.document_id, tx.document_number FROM inventory.ledger_entries e "
    "JOIN inventory.transactions tx ON tx.tenant_id = e.tenant_id AND tx.id = e.transaction_id "
    "WHERE e.tenant_id = :t AND "
)


def _ref(row: Row) -> DocumentRef:
    return DocumentRef(
        document_type=row["document_type"],
        document_id=row["document_id"],
        document_number=row["document_number"],
    )


@dataclass
class _Link:
    item_id: UUID  # the batch at the other end
    document: DocumentRef
    quantity: Decimal
    occurred_at: datetime


async def _entries(session: AsyncSession, tenant: UUID, where: str, params: dict[str, Any]) -> list[Row]:
    result = await session.execute(text(_ENTRY + where), {"t": tenant, **params})  # noqa: S608
    return list(result.mappings().all())


def _grouped(rows: list[Row], key: str) -> dict[tuple[UUID, UUID], _Link]:
    """Sum entries per (``key`` column, document); ``item_id`` is the stock item of the entries."""
    out: dict[tuple[UUID, UUID], _Link] = {}
    for r in rows:
        k = (r[key], r["document_id"])
        if k in out:
            out[k].quantity += Decimal(r["quantity"])
            out[k].occurred_at = max(out[k].occurred_at, r["occurred_at"])
        else:
            out[k] = _Link(r["stock_item_id"], _ref(r), Decimal(r["quantity"]), r["occurred_at"])
    return out


async def _made_from(session: AsyncSession, tenant: UUID, ids: set[UUID]) -> dict[UUID, list[_Link]]:
    """For each batch made by production: what its production issue(s) consumed."""
    made = await _entries(
        session,
        tenant,
        "e.kind = 'production' AND e.direction = 'in' AND e.document_id IS NOT NULL "
        "AND e.stock_item_id = ANY(:ids)",
        {"ids": list(ids)},
    )
    by_document: dict[UUID, set[UUID]] = defaultdict(set)
    for r in made:
        by_document[r["document_id"]].add(r["stock_item_id"])
    if not by_document:
        return {}
    used = await _entries(
        session,
        tenant,
        "e.kind = 'consumption' AND e.direction = 'out' AND e.document_id = ANY(:docs)",
        {"docs": list(by_document)},
    )
    out: dict[UUID, list[_Link]] = defaultdict(list)
    for (_item, document_id), link in sorted(
        _grouped(used, "stock_item_id").items(), key=lambda kv: str(kv[0])
    ):
        for product in by_document[document_id]:
            out[product].append(link)
    return out


@dataclass
class _Use:
    document: DocumentRef
    quantity: Decimal
    occurred_at: datetime
    outputs: list[_Link]


async def _used_in(session: AsyncSession, tenant: UUID, ids: set[UUID]) -> dict[UUID, list[_Use]]:
    """For each batch: the issues that consumed it and what each of them produced."""
    used = await _entries(
        session,
        tenant,
        "e.kind = 'consumption' AND e.direction = 'out' AND e.document_id IS NOT NULL "
        "AND e.stock_item_id = ANY(:ids)",
        {"ids": list(ids)},
    )
    if not used:
        return {}
    uses = _grouped(used, "stock_item_id")
    made = await _entries(
        session,
        tenant,
        "e.kind = 'production' AND e.direction = 'in' AND e.document_id = ANY(:docs)",
        {"docs": list({document_id for _, document_id in uses})},
    )
    outputs: dict[UUID, list[_Link]] = defaultdict(list)
    for (_item, document_id), link in _grouped(made, "stock_item_id").items():
        outputs[document_id].append(link)
    out: dict[UUID, list[_Use]] = defaultdict(list)
    for (item_id, document_id), link in sorted(uses.items(), key=lambda kv: kv[1].occurred_at):
        out[item_id].append(
            _Use(link.document, link.quantity, link.occurred_at, outputs.get(document_id, []))
        )
    return out


async def _items(session: AsyncSession, tenant: UUID, ids: set[UUID]) -> dict[UUID, TraceItem]:
    rows = (
        await session.execute(
            text(
                "SELECT i.id, i.kind, i.code, i.sku_id, k.sku_code, k.name AS sku_name, "
                "k.base_uom_code AS uom_code, i.pack_id, p.code AS pack_code, i.manufacture_date, "
                "i.expiry_date "
                "FROM inventory.stock_items i "
                "JOIN inventory.skus k ON k.tenant_id = i.tenant_id AND k.id = i.sku_id "
                "LEFT JOIN inventory.packs p ON p.tenant_id = i.tenant_id AND p.id = i.pack_id "
                "WHERE i.tenant_id = :t AND i.id = ANY(:ids)"
            ),
            {"t": tenant, "ids": list(ids)},
        )
    ).mappings()
    items = {r["id"]: dict(r) for r in rows}
    # a unit serialised later has no receipt of its own: its pack was received (through another item)
    arrivals = (
        await session.execute(
            text(
                "SELECT i.id AS item_id, e.stock_item_id = i.id AS direct, e.transaction_id, e.kind, "
                "e.quantity, e.occurred_at, e.document_type, e.document_id, tx.document_number "
                "FROM inventory.stock_items i "
                "JOIN inventory.stock_items m ON m.tenant_id = i.tenant_id "
                "AND (m.id = i.id OR (i.pack_id IS NOT NULL AND m.pack_id = i.pack_id)) "
                "JOIN inventory.ledger_entries e ON e.tenant_id = m.tenant_id AND e.stock_item_id = m.id "
                "AND e.direction = 'in' AND e.kind IN ('receipt', 'production') "
                "JOIN inventory.transactions tx ON tx.tenant_id = e.tenant_id AND tx.id = e.transaction_id "
                "WHERE i.tenant_id = :t AND i.id = ANY(:ids) ORDER BY e.occurred_at"
            ),
            {"t": tenant, "ids": list(ids)},
        )
    ).mappings()
    found: dict[UUID, list[Row]] = defaultdict(list)
    for r in arrivals:
        found[r["item_id"]].append(r)
    out: dict[UUID, TraceItem] = {}
    for item_id, item in items.items():
        rows_of = found.get(item_id, [])
        direct = [r for r in rows_of if r["direct"]]
        origins: dict[UUID, dict[str, Any]] = {}
        for r in direct or rows_of:
            if r["transaction_id"] in origins:
                origins[r["transaction_id"]]["quantity"] += Decimal(r["quantity"])
            else:
                origins[r["transaction_id"]] = {
                    "kind": r["kind"],
                    "document_type": r["document_type"],
                    "document_id": r["document_id"],
                    "document_number": r["document_number"],
                    "quantity": Decimal(r["quantity"]),
                    "occurred_at": r["occurred_at"],
                }
        out[item_id] = TraceItem.model_validate(
            {**item, "stock_item_id": item_id, "origins": list(origins.values())}
        )
    return out


# --- walking the chain ---------------------------------------------------------------------------------


class _Budget:
    def __init__(self) -> None:
        self.left = MAX_NODES
        self.truncated = False

    def take(self) -> bool:
        if self.left <= 0:
            self.truncated = True
            return False
        self.left -= 1
        return True


async def _walk_back(
    session: AsyncSession, tenant: UUID, root: UUID
) -> tuple[dict[UUID, list[_Link]], set[UUID], bool]:
    graph: dict[UUID, list[_Link]] = {}
    seen, frontier = {root}, {root}
    for _ in range(MAX_DEPTH):
        if not frontier:
            break
        links = await _made_from(session, tenant, frontier)
        graph.update(links)
        frontier = {link.item_id for ls in links.values() for link in ls} - seen
        seen |= frontier
    return graph, seen, bool(frontier)


async def _walk_forward(
    session: AsyncSession, tenant: UUID, root: UUID
) -> tuple[dict[UUID, list[_Use]], set[UUID], bool]:
    graph: dict[UUID, list[_Use]] = {}
    seen, frontier = {root}, {root}
    for _ in range(MAX_DEPTH):
        if not frontier:
            break
        uses = await _used_in(session, tenant, frontier)
        graph.update(uses)
        frontier = {o.item_id for us in uses.values() for u in us for o in u.outputs} - seen
        seen |= frontier
    return graph, seen, bool(frontier)


def _inputs_tree(
    item_id: UUID,
    graph: dict[UUID, list[_Link]],
    items: dict[UUID, TraceItem],
    budget: _Budget,
    path: frozenset[UUID],
) -> list[InputNode]:
    out: list[InputNode] = []
    for link in graph.get(item_id, []):
        if link.item_id in path or link.item_id not in items or not budget.take():
            continue
        children = _inputs_tree(link.item_id, graph, items, budget, path | {link.item_id})
        out.append(
            InputNode(
                item=items[link.item_id], document=link.document, quantity=link.quantity, inputs=children
            )
        )
    return out


def _uses_tree(
    item_id: UUID,
    graph: dict[UUID, list[_Use]],
    items: dict[UUID, TraceItem],
    budget: _Budget,
    path: frozenset[UUID],
) -> list[UseNode]:
    out: list[UseNode] = []
    for use in graph.get(item_id, []):
        if not budget.take():
            break
        outputs: list[OutputNode] = []
        for o in use.outputs:
            if o.item_id in path or o.item_id not in items or not budget.take():
                continue
            further = _uses_tree(o.item_id, graph, items, budget, path | {o.item_id})
            outputs.append(OutputNode(item=items[o.item_id], quantity=o.quantity, used_in=further))
        out.append(
            UseNode(
                document=use.document, quantity=use.quantity, occurred_at=use.occurred_at, outputs=outputs
            )
        )
    return out


# --- endpoints ---------------------------------------------------------------------------------------


def _in_scope_sql(principal: Principal, params: dict[str, Any]) -> str:
    """The stock item has been somewhere in the caller's facilities."""
    scope = scope_sql(principal, "sf.path", params)
    return (
        "EXISTS (SELECT 1 FROM inventory.ledger_entries se "  # noqa: S608
        "JOIN inventory.facilities sf ON sf.tenant_id = se.tenant_id AND sf.id = se.facility_id "
        f"WHERE se.tenant_id = i.tenant_id AND se.stock_item_id = i.id AND {scope})"
    )


@router.get(
    "/stock-items",
    summary="Find batches, units and pack contents by code, including stock that is used up",
    description="Matches the stock code, the pack code, the supplier's code or the number of the document "
    "that brought the stock in (RC-…, IS-…).",
)
async def list_stock_items(
    principal: Reader,
    session: Session,
    q: Annotated[str | None, Query(max_length=100)] = None,
    sku_id: UUID | None = None,
    document_id: Annotated[
        UUID | None, Query(description="Only what this receipt or production issue brought in")
    ] = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[StockItemOut]:
    params: dict[str, Any] = {"t": principal.tenant_id, "doc": document_id}
    where = ["i.tenant_id = :t", _in_scope_sql(principal, params)]
    if sku_id is not None:
        where.append("i.sku_id = :sku")
        params["sku"] = sku_id
    arrival = (
        "e.tenant_id = i.tenant_id AND e.stock_item_id = i.id AND e.direction = 'in' "
        "AND e.kind IN ('receipt', 'production') AND (CAST(:doc AS uuid) IS NULL OR e.document_id = :doc)"
    )
    if document_id is not None:
        where.append(f"EXISTS (SELECT 1 FROM inventory.ledger_entries e WHERE {arrival})")  # noqa: S608
    if q:
        params["q"] = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append(
            "(i.code ILIKE :q ESCAPE '\\' OR p.code ILIKE :q ESCAPE '\\' "
            "OR src.document_number ILIKE :q ESCAPE '\\' OR EXISTS (SELECT 1 FROM inventory.supplier_codes c "
            "WHERE c.tenant_id = i.tenant_id AND (c.stock_item_id = i.id OR c.pack_id = i.pack_id) "
            "AND c.code ILIKE :q ESCAPE '\\'))"
        )
    body = (
        "FROM inventory.stock_items i "  # noqa: S608
        "JOIN inventory.skus k ON k.tenant_id = i.tenant_id AND k.id = i.sku_id "
        "LEFT JOIN inventory.packs p ON p.tenant_id = i.tenant_id AND p.id = i.pack_id "
        "LEFT JOIN inventory.transactions src ON src.tenant_id = i.tenant_id "
        "AND src.id = coalesce(p.transaction_id, i.transaction_id) "
        "CROSS JOIN LATERAL (SELECT coalesce(sum(h.quantity), 0) AS on_hand, "
        "coalesce(sum(h.quantity) FILTER (WHERE h.qc_status = 'pending'), 0) AS on_hand_pending, "
        "coalesce(sum(h.quantity) FILTER (WHERE h.qc_status = 'failed'), 0) AS on_hand_failed "
        "FROM inventory.holdings h WHERE h.tenant_id = i.tenant_id AND h.stock_item_id = i.id) h "
        f"WHERE {' AND '.join(where)}"
    )
    total = (await session.execute(text(f"SELECT count(*) {body}"), params)).scalar_one()  # noqa: S608
    rows = (
        await session.execute(
            text(
                "SELECT i.id AS stock_item_id, i.kind, i.code, i.sku_id, k.sku_code, k.name AS sku_name, "  # noqa: S608
                "k.base_uom_code AS uom_code, i.pack_id, p.code AS pack_code, i.unit_index, i.expiry_date, "
                f"(SELECT coalesce(sum(e.quantity), 0) FROM inventory.ledger_entries e WHERE {arrival}) "
                "AS received, h.on_hand, h.on_hand_pending, h.on_hand_failed, "
                "src.document_type AS source_type, src.document_id AS source_id, "
                f"src.document_number AS source_number {body} "
                "ORDER BY i.received_at DESC, p.code NULLS FIRST, i.unit_index NULLS FIRST, i.code "
                "LIMIT :_l OFFSET :_o"
            ),
            {**params, "_l": limit, "_o": offset},
        )
    ).mappings()
    items = [StockItemOut.model_validate(dict(r)) for r in rows]
    return Page[StockItemOut](items=items, total=int(total), limit=limit, offset=offset)


@router.get(
    "/stock-items/{stock_item_id}/trace", summary="Where a batch came from, what it went into and from"
)
async def trace_stock_item(stock_item_id: UUID, principal: Reader, session: Session) -> TraceOut:
    tenant = principal.tenant_id
    params: dict[str, Any] = {"t": tenant, "i": stock_item_id}
    scope = _in_scope_sql(principal, params)
    statement = f"SELECT 1 FROM inventory.stock_items i WHERE i.tenant_id = :t AND i.id = :i AND {scope}"  # noqa: S608
    visible = (await session.execute(text(statement), params)).first()
    if visible is None:
        raise NotFound("Stock item not found", code="STOCK_ITEM_NOT_FOUND")

    back, back_seen, back_cut = await _walk_back(session, tenant, stock_item_id)
    forward, forward_seen, forward_cut = await _walk_forward(session, tenant, stock_item_id)
    items = await _items(session, tenant, back_seen | forward_seen)
    budget = _Budget()
    root = frozenset({stock_item_id})
    inputs = _inputs_tree(stock_item_id, back, items, budget, root)
    used_in = _uses_tree(stock_item_id, forward, items, budget, root)

    events = (
        await session.execute(
            text(
                "SELECT e.occurred_at, e.kind, e.direction, e.quantity, e.qc_status, e.facility_id, "
                "f.code AS facility_code, st.code AS store_code, e.document_type, e.document_id, "
                "tx.document_number, e.actor FROM inventory.ledger_entries e "
                "JOIN inventory.transactions tx ON tx.tenant_id = e.tenant_id AND tx.id = e.transaction_id "
                "JOIN inventory.facilities f ON f.tenant_id = e.tenant_id AND f.id = e.facility_id "
                "JOIN inventory.stores st ON st.tenant_id = e.tenant_id AND st.id = e.store_id "
                "WHERE e.tenant_id = :t AND e.stock_item_id = :i "
                "ORDER BY e.occurred_at, e.direction DESC, e.id"
            ),
            {"t": tenant, "i": stock_item_id},
        )
    ).mappings()
    on_hand = (
        await session.execute(
            text(
                "SELECT h.facility_id, f.code AS facility_code, st.code AS store_code, h.qc_status, "
                "h.quantity FROM inventory.holdings h "
                "JOIN inventory.facilities f ON f.tenant_id = h.tenant_id AND f.id = h.facility_id "
                "JOIN inventory.stores st ON st.tenant_id = h.tenant_id AND st.id = h.store_id "
                "WHERE h.tenant_id = :t AND h.stock_item_id = :i AND h.quantity > 0 ORDER BY f.path, st.code"
            ),
            {"t": tenant, "i": stock_item_id},
        )
    ).mappings()
    delivered = (
        await session.execute(
            text(
                "SELECT d.stock_item_id, i.code, k.sku_code, d.customer_id, d.customer_code, "
                "d.customer_name, d.customer_order_id, d.customer_order_number, d.document_id, "
                "d.document_number, sum(d.quantity) AS quantity, max(d.dispatched_at) AS dispatched_at "
                "FROM inventory.dispatch_lines d "
                "JOIN inventory.stock_items i ON i.tenant_id = d.tenant_id AND i.id = d.stock_item_id "
                "JOIN inventory.skus k ON k.tenant_id = d.tenant_id AND k.id = d.sku_id "
                "WHERE d.tenant_id = :t AND d.stock_item_id = ANY(:ids) "
                "GROUP BY d.stock_item_id, i.code, k.sku_code, d.customer_id, d.customer_code, "
                "d.customer_name, d.customer_order_id, d.customer_order_number, d.document_id, "
                "d.document_number ORDER BY dispatched_at DESC LIMIT :n"
            ),
            {"t": tenant, "ids": list(forward_seen), "n": MAX_NODES},
        )
    ).mappings()
    return TraceOut(
        item=items[stock_item_id],
        on_hand=[OnHand.model_validate(dict(r)) for r in on_hand],
        events=[TraceEvent.model_validate(dict(r)) for r in events],
        inputs=inputs,
        used_in=used_in,
        delivered_to=[Delivery.model_validate(dict(r)) for r in delivered],
        truncated=back_cut or forward_cut or budget.truncated,
    )
