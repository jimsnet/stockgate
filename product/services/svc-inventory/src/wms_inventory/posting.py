"""The posting engine behind ``POST /transactions`` (ADR-004).

Every quantity change goes through ``Posting.move``: it updates the holding(s) and appends ledger entries
in the caller's transaction. Before any change, the SKUs a transaction touches are locked in a fixed order
(transaction-scoped advisory locks), so concurrent postings on the same SKU run one after the other and
never deadlock; postings on different SKUs run in parallel.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.errors import Conflict, NotFound, ProblemError

from . import numbering
from .common import Catalog, Facility, Row, Sku, Store, check_precision, require_active
from .models import CreatedItem, CreatedPack, Movement, QcStatus, ReservationOut, SupplierCodeOut, TransitOut

ZERO = Decimal(0)


@dataclass
class Item:
    id: UUID
    sku_id: UUID
    kind: str
    code: str
    pack_id: UUID | None
    unit_index: int | None
    expiry_date: date | None
    received_at: datetime
    manufacture_date: date | None = None


def _item(row: Row) -> Item:
    return Item(
        id=row["id"],
        sku_id=row["sku_id"],
        kind=row["kind"],
        code=row["code"],
        pack_id=row["pack_id"],
        unit_index=row["unit_index"],
        expiry_date=row["expiry_date"],
        received_at=row["received_at"],
        manufacture_date=row["manufacture_date"],
    )


def insufficient(available: Decimal, requested: Decimal, item: Item | None = None) -> Conflict:
    extras: dict[str, Any] = {"available": str(available), "requested": str(requested)}
    if item is not None:
        extras["code"] = item.code
    return Conflict("Not enough stock", code="INSUFFICIENT_STOCK", extras=extras)


class Posting:
    def __init__(
        self,
        session: AsyncSession,
        principal: Principal,
        *,
        transaction_id: UUID,
        kind: str,
        document_type: str | None,
        document_id: UUID | None,
        occurred_at: datetime,
    ) -> None:
        self.session = session
        self.principal = principal
        self.tenant = principal.tenant_id
        self.catalog = Catalog(session, self.tenant)
        self.transaction_id = transaction_id
        self.kind = kind
        self.document_type = document_type
        self.document_id = document_id
        self.occurred_at = occurred_at
        self.today = occurred_at.astimezone(UTC).date()
        self.movements: list[Movement] = []
        self.packs: list[CreatedPack] = []
        self.items: list[CreatedItem] = []
        self.reservations: list[ReservationOut] = []
        self.transit: list[TransitOut] = []
        self.supplier_codes: list[SupplierCodeOut] = []
        # the supplier of the receipt line being posted; recorded on the packs and stock items it creates
        self.supplier_id: UUID | None = None
        # likewise its manufacture date, recorded on the stock items it creates
        self.manufacture_date: date | None = None
        self._item_cache: dict[UUID, Item] = {}
        self._codes: numbering.NumberingOut | None = None

    async def codes(self) -> numbering.NumberingOut:
        """How the tenant forms new pack, group, unit and lot codes."""
        if self._codes is None:
            self._codes = await numbering.load(self.session, self.tenant)
        return self._codes

    @property
    def arrival_kind(self) -> str:
        """Ledger kind of received stock: made by a production issue, or delivered by a supplier."""
        return "production" if self.document_type == "stock_issue" else "receipt"

    # --- locking and lookups ---------------------------------------------------------------------------

    async def lock_skus(self, sku_ids: Iterable[UUID]) -> None:
        for sku_id in sorted(set(sku_ids), key=str):
            await self.session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                {"k": f"inventory:{self.tenant}:{sku_id}"},
            )

    async def item(self, item_id: UUID) -> Item:
        if item_id not in self._item_cache:
            row = (
                (
                    await self.session.execute(
                        text("SELECT * FROM inventory.stock_items WHERE tenant_id = :t AND id = :i"),
                        {"t": self.tenant, "i": item_id},
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise NotFound(
                    "Stock item not found", code="STOCK_ITEM_NOT_FOUND", extras={"id": str(item_id)}
                )
            self._item_cache[item_id] = _item(row)
        return self._item_cache[item_id]

    async def position(self, facility_id: UUID, store_id: UUID | None) -> tuple[Facility, Store]:
        facility = await self.catalog.facility(facility_id)
        self.principal.require_facility(facility.path)
        store = await self.catalog.store(store_id) if store_id else await self.catalog.default_store()
        return facility, store

    async def holding(self, item_id: UUID, facility_id: UUID, store_id: UUID, status: str) -> Row | None:
        result = await self.session.execute(
            text(
                "SELECT * FROM inventory.holdings WHERE tenant_id = :t AND stock_item_id = :i "
                "AND facility_id = :f AND store_id = :s AND qc_status = :q FOR UPDATE"
            ),
            {"t": self.tenant, "i": item_id, "f": facility_id, "s": store_id, "q": status},
        )
        return result.mappings().one_or_none()

    async def holdings_of(self, item_id: UUID) -> list[Row]:
        result = await self.session.execute(
            text(
                "SELECT * FROM inventory.holdings WHERE tenant_id = :t AND stock_item_id = :i "
                "AND quantity > 0 FOR UPDATE"
            ),
            {"t": self.tenant, "i": item_id},
        )
        return list(result.mappings().all())

    # --- quantity changes ------------------------------------------------------------------------------

    async def move(
        self,
        item: Item,
        facility_id: UUID,
        store_id: UUID,
        from_status: QcStatus | None,
        to_status: QcStatus | None,
        quantity: Decimal,
        ledger_kind: str,
        *,
        from_reserved: Decimal = ZERO,
        to_facility_id: UUID | None = None,
        to_store_id: UUID | None = None,
        to_item: Item | None = None,
    ) -> UUID | None:
        """Take ``quantity`` out of one holding and/or put it into another. Returns the target holding.

        ``from_reserved`` is the part of the quantity covered by a reservation being consumed; the rest
        must be free (not reserved) stock.
        """
        if from_status is not None:
            source = await self.holding(item.id, facility_id, store_id, from_status)
            free = (Decimal(source["quantity"]) - Decimal(source["reserved"])) if source else ZERO
            if source is None or quantity - from_reserved > free:
                raise insufficient(free, quantity, item)
            await self.session.execute(
                text(
                    "UPDATE inventory.holdings SET quantity = quantity - :q, reserved = reserved - :r, "
                    "updated_at = now() WHERE tenant_id = :t AND id = :id"
                ),
                {"q": quantity, "r": from_reserved, "t": self.tenant, "id": source["id"]},
            )
            await self._ledger(item, facility_id, store_id, from_status, "out", quantity, ledger_kind)
        target_id: UUID | None = None
        if to_status is not None:
            target = to_item or item
            facility = to_facility_id or facility_id
            store = to_store_id or store_id
            target_id = (
                await self.session.execute(
                    text(
                        "INSERT INTO inventory.holdings "
                        "(tenant_id, id, stock_item_id, sku_id, facility_id, store_id, qc_status, quantity) "
                        "VALUES (:t, :id, :i, :sku, :f, :s, :q, :qty) "
                        "ON CONFLICT (tenant_id, stock_item_id, facility_id, store_id, qc_status) "
                        "DO UPDATE SET quantity = inventory.holdings.quantity + EXCLUDED.quantity, "
                        "updated_at = now() RETURNING id"
                    ),
                    {
                        "t": self.tenant,
                        "id": uuid4(),
                        "i": target.id,
                        "sku": target.sku_id,
                        "f": facility,
                        "s": store,
                        "q": to_status,
                        "qty": quantity,
                    },
                )
            ).scalar_one()
            await self._ledger(target, facility, store, to_status, "in", quantity, ledger_kind)
            if target is not item:
                self._record(target, facility, store, None, to_status, quantity, ledger_kind)
                self._record(item, facility_id, store_id, from_status, None, quantity, ledger_kind)
                return target_id
        self._record(item, facility_id, store_id, from_status, to_status, quantity, ledger_kind)
        return target_id

    def _record(
        self,
        item: Item,
        facility_id: UUID,
        store_id: UUID,
        from_status: QcStatus | None,
        to_status: QcStatus | None,
        quantity: Decimal,
        ledger_kind: str,
    ) -> None:
        self.movements.append(
            Movement(
                stock_item_id=item.id,
                code=item.code,
                item_kind=item.kind,
                sku_id=item.sku_id,
                facility_id=facility_id,
                store_id=store_id,
                from_status=from_status,
                to_status=to_status,
                quantity=quantity,
                ledger_kind=ledger_kind,
            )
        )

    async def _ledger(
        self,
        item: Item,
        facility_id: UUID,
        store_id: UUID,
        status: str,
        direction: str,
        quantity: Decimal,
        ledger_kind: str,
    ) -> None:
        await self.session.execute(
            text(
                "INSERT INTO inventory.ledger_entries (tenant_id, id, transaction_id, occurred_at, sku_id, "
                "stock_item_id, facility_id, store_id, qc_status, direction, quantity, kind, "
                "document_type, document_id, actor) VALUES (:t, :id, :tx, :at, :sku, :i, :f, :s, :q, :d, "
                ":qty, :k, :dt, :di, :a)"
            ),
            {
                "t": self.tenant,
                "id": uuid4(),
                "tx": self.transaction_id,
                "at": self.occurred_at,
                "sku": item.sku_id,
                "i": item.id,
                "f": facility_id,
                "s": store_id,
                "q": status,
                "d": direction,
                "qty": quantity,
                "k": ledger_kind,
                "dt": self.document_type,
                "di": self.document_id,
                "a": self.principal.user_id,
            },
        )

    # --- creating stock identity -------------------------------------------------------------------

    async def next_numbers(self, counter: str, count: int) -> int:
        """Reserve ``count`` consecutive numbers of a per-tenant counter; returns the first."""
        last = (
            await self.session.execute(
                text(
                    "INSERT INTO inventory.code_counters (tenant_id, name, value) VALUES (:t, :n, :c) "
                    "ON CONFLICT (tenant_id, name) DO UPDATE SET value = inventory.code_counters.value + "
                    "EXCLUDED.value RETURNING value"
                ),
                {"t": self.tenant, "n": counter, "c": count},
            )
        ).scalar_one()
        return int(last) - count + 1

    async def new_pack(self, sku: Sku, number: int, quantity: Decimal) -> CreatedPack:
        pack = CreatedPack(
            id=uuid4(),
            code=(await self.codes()).pack_code(number),
            sku_id=sku.id,
            received_quantity=quantity,
            supplier_id=self.supplier_id,
        )
        await self.session.execute(
            text(
                "INSERT INTO inventory.packs (tenant_id, id, sku_id, code, received_quantity, "
                "transaction_id, received_at, supplier_id) VALUES (:t, :id, :sku, :code, :q, :tx, :at, :sup)"
            ),
            {
                "t": self.tenant,
                "id": pack.id,
                "sku": sku.id,
                "code": pack.code,
                "q": quantity,
                "tx": self.transaction_id,
                "at": self.occurred_at,
                "sup": self.supplier_id,
            },
        )
        self.packs.append(pack)
        return pack

    async def new_item(
        self,
        sku_id: UUID,
        kind: str,
        code: str,
        *,
        pack_id: UUID | None = None,
        unit_index: int | None = None,
        expiry_date: date | None = None,
        received_at: datetime | None = None,
        manufacture_date: date | None = None,
    ) -> Item:
        made = manufacture_date or self.manufacture_date
        if made is not None and expiry_date is not None and made > expiry_date:
            raise ProblemError(
                "The expiry date is before the manufacture date",
                status=422,
                code="EXPIRY_BEFORE_MANUFACTURE",
                extras={"manufacture_date": made.isoformat(), "expiry_date": expiry_date.isoformat()},
            )
        item = Item(
            id=uuid4(),
            sku_id=sku_id,
            kind=kind,
            code=code,
            pack_id=pack_id,
            unit_index=unit_index,
            expiry_date=expiry_date,
            received_at=received_at or self.occurred_at,
            manufacture_date=made,
        )
        await self.session.execute(
            text(
                "INSERT INTO inventory.stock_items (tenant_id, id, sku_id, kind, code, pack_id, "
                "unit_index, expiry_date, received_at, transaction_id, supplier_id, manufacture_date) "
                "VALUES (:t, :id, :sku, :k, :c, :p, :u, :e, :r, :tx, "
                "coalesce(:sup, (SELECT supplier_id FROM inventory.packs WHERE tenant_id = :t AND id = :p)), "
                ":m)"
            ),
            {
                "t": self.tenant,
                "id": item.id,
                "sku": sku_id,
                "k": kind,
                "c": code,
                "p": pack_id,
                "u": unit_index,
                "e": expiry_date,
                "r": item.received_at,
                "tx": self.transaction_id,
                "sup": self.supplier_id,
                "m": made,
            },
        )
        self._item_cache[item.id] = item
        self.items.append(
            CreatedItem(
                id=item.id,
                kind=kind,
                code=code,
                sku_id=sku_id,
                pack_id=pack_id,
                unit_index=unit_index,
                expiry_date=expiry_date,
                manufacture_date=made,
            )
        )
        return item

    def default_expiry(self, sku: Sku, given: date | None, made: date | None = None) -> date | None:
        """Shelf life counts from the manufacture date when it is known, else from the receipt date."""
        if given is not None:
            return given
        if sku.shelf_life_days:
            return (made or self.today) + timedelta(days=sku.shelf_life_days)
        return None

    # --- checks shared by kinds ------------------------------------------------------------------------

    def check_quantity(self, sku: Sku, quantity: Decimal) -> None:
        check_precision(sku, quantity)

    @staticmethod
    def check_usable(item: Item, store: Store, today: date) -> None:
        """Stock leaving through consumption or a reservation must be allocatable."""
        if not store.allocatable or store.status != "active":
            raise Conflict(
                "Stock in this store cannot be used", code="STORE_NOT_ALLOCATABLE", extras={"code": item.code}
            )
        if item.expiry_date is not None and item.expiry_date < today:
            raise Conflict(
                "This stock has expired",
                code="STOCK_EXPIRED",
                extras={"code": item.code, "expiry_date": item.expiry_date.isoformat()},
            )


def pack_count(quantity: int, block_size: int) -> int:
    return math.ceil(quantity / block_size)


def require_receivable(sku: Sku, facility: Facility, store: Store) -> None:
    require_active("SKU", sku.status, "SKU_INACTIVE")
    require_active("facility", facility.status, "FACILITY_INACTIVE")
    require_active("store", store.status, "STORE_INACTIVE")


def not_applicable(field: str, why: str) -> ProblemError:
    return ProblemError(f"{field} {why}", status=422, code="FIELD_NOT_APPLICABLE", extras={"field": field})
