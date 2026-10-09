"""Business rules of each transaction kind. Each ``post_*`` runs inside ``Posting`` (one DB transaction)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import text
from wms_common.errors import Conflict, NotFound, ProblemError

from .allocation import PreviewIn, allocate
from .common import Row, Sku
from .models import (
    MAX_UNITS_PER_LINE,
    AdjustmentTransaction,
    ConsumptionLine,
    ConsumptionTransaction,
    DispatchTransaction,
    QcStatus,
    QcTransaction,
    ReceiptLine,
    ReceiptTransaction,
    ReleaseTransaction,
    ReservationOut,
    ReserveTransaction,
    SerializeTransaction,
    SupplierCodeOut,
)
from .posting import ZERO, Item, Posting, insufficient, not_applicable, pack_count, require_receivable

# --- which SKUs a transaction touches (locked before any change) ---------------------------------------


async def skus_of(posting: Posting, body: object) -> set[UUID]:
    skus: set[UUID] = set()
    lines = getattr(body, "lines", [])
    for line in lines:
        if getattr(line, "sku_id", None) is not None:
            skus.add(line.sku_id)
        if getattr(line, "stock_item_id", None) is not None:
            skus.add((await posting.item(line.stock_item_id)).sku_id)
        if getattr(line, "pack_id", None) is not None:
            skus.add(await _pack_sku(posting, line.pack_id))
        if getattr(line, "reservation_id", None) is not None:
            reservation = await _reservation(posting, line.reservation_id, lock=False)
            skus.add(UUID(str(reservation["sku_id"])))
        if getattr(line, "transit_id", None) is not None:
            skus.add((await transit_row(posting, line.transit_id, lock=False))["sku_id"])
    return skus


async def transit_row(posting: Posting, transit_id: UUID, *, lock: bool = True) -> Row:
    statement = "SELECT * FROM inventory.transit WHERE tenant_id = :t AND id = :i"
    if lock:
        statement += " FOR UPDATE"
    row = (
        (await posting.session.execute(text(statement), {"t": posting.tenant, "i": transit_id}))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise NotFound("In-transit stock not found", code="TRANSIT_NOT_FOUND", extras={"id": str(transit_id)})
    return row


async def _pack_sku(posting: Posting, pack_id: UUID) -> UUID:
    sku_id = (
        await posting.session.execute(
            text("SELECT sku_id FROM inventory.packs WHERE tenant_id = :t AND id = :i"),
            {"t": posting.tenant, "i": pack_id},
        )
    ).scalar_one_or_none()
    if sku_id is None:
        raise NotFound("Pack not found", code="PACK_NOT_FOUND", extras={"id": str(pack_id)})
    return UUID(str(sku_id))


async def _reservation(posting: Posting, reservation_id: UUID, *, lock: bool = True) -> dict[str, object]:
    statement = "SELECT * FROM inventory.reservations WHERE tenant_id = :t AND id = :i"
    if lock:
        statement += " FOR UPDATE"
    row = (
        (await posting.session.execute(text(statement), {"t": posting.tenant, "i": reservation_id}))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise NotFound(
            "Reservation not found", code="RESERVATION_NOT_FOUND", extras={"id": str(reservation_id)}
        )
    return dict(row)


# --- receipt -------------------------------------------------------------------------------------------


async def post_receipt(posting: Posting, body: ReceiptTransaction) -> None:
    # concurrent receipts of the same supplier code queue up here (in a fixed order, so never deadlock)
    keys = {(line.supplier_id, line.supplier_code) for line in body.lines if line.supplier_code is not None}
    for supplier_id, code in sorted(keys, key=str):
        await posting.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
            {"k": f"inventory:{posting.tenant}:supplier-code:{supplier_id}:{code}"},
        )
    for line in body.lines:
        if line.supplier_id is None and posting.arrival_kind != "production":
            raise ProblemError("Received stock needs its supplier", status=422, code="SUPPLIER_REQUIRED")
        sku = await posting.catalog.sku(line.sku_id)
        facility, store = await posting.position(line.facility_id, line.store_id)
        require_receivable(sku, facility, store)
        posting.check_quantity(sku, line.quantity)
        status = "pending" if sku.requires_qc else "passed"
        # a day's slack: the receiving site's date may be ahead of UTC
        if line.manufacture_date is not None and line.manufacture_date > posting.today + timedelta(days=1):
            raise ProblemError(
                "The manufacture date is in the future",
                status=422,
                code="MANUFACTURE_DATE_FUTURE",
                extras={"manufacture_date": line.manufacture_date.isoformat()},
            )
        expiry = posting.default_expiry(sku, line.expiry_date, line.manufacture_date)
        posting.supplier_id = line.supplier_id
        posting.manufacture_date = line.manufacture_date
        first_pack, first_item = len(posting.packs), len(posting.items)
        lot: Item | None = None
        if sku.tracking_mode == "lot_quantity":
            lot = await _receive_lot(posting, sku, line, facility.id, store.id, status, expiry)
        elif sku.units_at_receipt:
            await _receive_units(posting, sku, line, facility.id, store.id, status, expiry)
        else:
            await _receive_groups(posting, sku, line, facility.id, store.id, status, expiry)
        if line.supplier_code is not None:
            await _register_supplier_code(posting, line, lot, first_pack, first_item)
    posting.supplier_id = None
    posting.manufacture_date = None


async def _register_supplier_code(
    posting: Posting, line: ReceiptLine, lot: Item | None, first_pack: int, first_item: int
) -> None:
    assert line.supplier_code is not None
    packs = posting.packs[first_pack:]
    if lot is None and len(packs) != 1:
        raise ProblemError(
            "A supplier code names one pack; receive each labelled pack on its own line",
            status=422,
            code="SUPPLIER_CODE_ONE_PACK",
            extras={"packs": len(packs)},
        )
    previous = (
        (
            await posting.session.execute(
                text(
                    "SELECT c.received_at, p.code AS pack_code, i.code AS stock_item_code "
                    "FROM inventory.supplier_codes c "
                    "JOIN inventory.stock_items i ON i.tenant_id = c.tenant_id AND i.id = c.stock_item_id "
                    "LEFT JOIN inventory.packs p ON p.tenant_id = c.tenant_id AND p.id = c.pack_id "
                    "WHERE c.tenant_id = :t AND c.supplier_id = :s AND c.code = :c "
                    "AND c.override_reason IS NULL"
                ),
                {"t": posting.tenant, "s": line.supplier_id, "c": line.supplier_code},
            )
        )
        .mappings()
        .one_or_none()
    )
    if previous is not None and line.override_reason is None:
        raise Conflict(
            "This supplier code was already received",
            code="DUPLICATE_SUPPLIER_CODE",
            extras={
                "supplier_code": line.supplier_code,
                "pack_code": previous["pack_code"],
                "stock_item_code": previous["stock_item_code"],
                "received_at": previous["received_at"].isoformat(),
            },
        )
    # an override only matters for a repeat; a first receipt is the one the code is unique for
    override_reason, override_by = (line.override_reason, line.override_by) if previous else (None, None)
    if lot is not None:
        item_id, item_code, pack_id, pack_code = lot.id, lot.code, None, None
    else:
        created = next(i for i in posting.items[first_item:] if i.pack_id == packs[0].id)
        item_id, item_code, pack_id, pack_code = created.id, created.code, packs[0].id, packs[0].code
    out = SupplierCodeOut(
        id=uuid4(),
        supplier_id=line.supplier_id,
        code=line.supplier_code,
        raw=line.supplier_raw,
        sku_id=line.sku_id,
        pack_id=pack_id,
        pack_code=pack_code,
        stock_item_id=item_id,
        stock_item_code=item_code,
        transaction_id=posting.transaction_id,
        received_at=posting.occurred_at,
        override_reason=override_reason,
        override_by=override_by,
    )
    await posting.session.execute(
        text(
            "INSERT INTO inventory.supplier_codes (tenant_id, id, supplier_id, code, raw, sku_id, pack_id, "
            "stock_item_id, transaction_id, received_at, override_reason, override_by) "
            "VALUES (:t, :id, :s, :c, :raw, :sku, :p, :i, :tx, :at, :reason, :by)"
        ),
        {
            "t": posting.tenant,
            "id": out.id,
            "s": out.supplier_id,
            "c": out.code,
            "raw": out.raw,
            "sku": out.sku_id,
            "p": out.pack_id,
            "i": out.stock_item_id,
            "tx": out.transaction_id,
            "at": out.received_at,
            "reason": out.override_reason,
            "by": out.override_by,
        },
    )
    posting.supplier_codes.append(out)


async def _receive_lot(
    posting: Posting,
    sku: Sku,
    line: ReceiptLine,
    facility_id: UUID,
    store_id: UUID,
    status: str,
    expiry: date | None,
) -> Item:
    for field in ("block_size", "groups", "unit_expiry"):
        if getattr(line, field) is not None:
            raise not_applicable(field, "does not apply to lot-tracked SKUs")
    item: Item | None = None
    if line.lot_code is not None:
        row = (
            (
                await posting.session.execute(
                    text(
                        "SELECT * FROM inventory.stock_items WHERE tenant_id = :t AND sku_id = :s "
                        "AND kind = 'lot' AND code = :c"
                    ),
                    {"t": posting.tenant, "s": sku.id, "c": line.lot_code},
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is not None:
            item = await posting.item(row["id"])
            if line.expiry_date is not None and line.expiry_date != item.expiry_date:
                raise Conflict(
                    "This lot already exists with another expiry date",
                    code="LOT_EXPIRY_MISMATCH",
                    extras={
                        "code": item.code,
                        "expiry_date": item.expiry_date.isoformat() if item.expiry_date else None,
                    },
                )
            made = line.manufacture_date
            if made is not None and item.manufacture_date is not None and made != item.manufacture_date:
                raise Conflict(
                    "This lot already exists with another manufacture date",
                    code="LOT_MANUFACTURE_MISMATCH",
                    extras={"code": item.code, "manufacture_date": item.manufacture_date.isoformat()},
                )
        else:
            item = await posting.new_item(sku.id, "lot", line.lot_code, expiry_date=expiry)
    else:
        item = await posting.new_item(
            sku.id, "lot", await _generated_lot_code(posting, sku), expiry_date=expiry
        )
    await posting.move(item, facility_id, store_id, None, status, line.quantity, posting.arrival_kind)  # type: ignore[arg-type]
    return item


async def _generated_lot_code(posting: Posting, sku: Sku) -> str:
    day = posting.today.strftime("%Y%m%d")
    codes = await posting.codes()
    while True:
        number = await posting.next_numbers(f"lot:{day}", 1)
        code = codes.lot_code(posting.today, number)
        taken = (
            await posting.session.execute(
                text(
                    "SELECT 1 FROM inventory.stock_items WHERE tenant_id = :t AND sku_id = :s "
                    "AND kind = 'lot' AND code = :c"
                ),
                {"t": posting.tenant, "s": sku.id, "c": code},
            )
        ).first()
        if taken is None:  # an operator may have typed this number as a supplier lot before
            return code


def _whole_units(sku: Sku, quantity: Decimal) -> int:
    if quantity != quantity.to_integral_value():
        raise ProblemError(
            "Serialized items are counted in whole units",
            status=422,
            code="QUANTITY_PRECISION",
            extras={"sku_id": str(sku.id), "decimal_places": 0},
        )
    count = int(quantity)
    if count > MAX_UNITS_PER_LINE:
        raise ProblemError(
            f"At most {MAX_UNITS_PER_LINE} units per line",
            status=422,
            code="TOO_MANY_UNITS",
            extras={"max": MAX_UNITS_PER_LINE},
        )
    return count


async def _receive_units(
    posting: Posting,
    sku: Sku,
    line: ReceiptLine,
    facility_id: UUID,
    store_id: UUID,
    status: str,
    expiry: date | None,
) -> None:
    for field in ("lot_code", "groups"):
        if getattr(line, field) is not None:
            raise not_applicable(field, "does not apply to SKUs serialized at receipt")
    count = _whole_units(sku, line.quantity)
    if line.unit_expiry is not None and len(line.unit_expiry) != count:
        raise ProblemError(
            "unit_expiry needs one entry per unit",
            status=422,
            code="UNIT_EXPIRY_COUNT",
            extras={"units": count, "given": len(line.unit_expiry)},
        )
    block = line.block_size or sku.default_block_size or count
    packs = pack_count(count, block)
    first = await posting.next_numbers("pack", packs)
    unit = 0
    for n in range(packs):
        size = min(block, count - n * block)
        pack = await posting.new_pack(sku, first + n, Decimal(size))
        for index in range(1, size + 1):
            own = line.unit_expiry[unit] if line.unit_expiry is not None else None
            item = await posting.new_item(
                sku.id,
                "serial_item",
                (await posting.codes()).unit_code(pack.code, index),
                pack_id=pack.id,
                unit_index=index,
                expiry_date=own or expiry,
            )
            await posting.move(item, facility_id, store_id, None, status, Decimal(1), posting.arrival_kind)  # type: ignore[arg-type]
            unit += 1


async def _receive_groups(
    posting: Posting,
    sku: Sku,
    line: ReceiptLine,
    facility_id: UUID,
    store_id: UUID,
    status: str,
    expiry: date | None,
) -> None:
    """Expiry-group SKUs, and serialized SKUs whose units get codes later (``serialize_on = demand``).

    One pack with one group per expiry (``groups``), or packs of ``block_size`` (default: the SKU's usual
    pack size; the last pack holds the rest), or else one pack.
    """
    for field in ("lot_code", "unit_expiry"):
        if getattr(line, field) is not None:
            raise not_applicable(field, "does not apply to SKUs tracked by pack and expiry group")
    if sku.discrete:
        _whole_units(sku, line.quantity)

    if line.groups is not None:
        if line.block_size is not None:
            raise not_applicable("block_size", "cannot be combined with groups (groups describe one pack)")
        total = sum((g.quantity for g in line.groups), ZERO)
        if total != line.quantity:
            raise ProblemError(
                "The groups must add up to the received quantity",
                status=422,
                code="GROUPS_TOTAL_MISMATCH",
                extras={"quantity": str(line.quantity), "groups_total": str(total)},
            )
        for group in line.groups:
            posting.check_quantity(sku, group.quantity)
        pack = await posting.new_pack(sku, await posting.next_numbers("pack", 1), line.quantity)
        for n, group in enumerate(line.groups, start=1):
            item = await posting.new_item(
                sku.id,
                "expiry_group",
                (await posting.codes()).group_code(pack.code, n),
                pack_id=pack.id,
                expiry_date=group.expiry_date or expiry,
            )
            await posting.move(
                item,
                facility_id,
                store_id,
                None,
                status,  # type: ignore[arg-type]
                group.quantity,
                posting.arrival_kind,
            )
        return

    sizes = [line.quantity]
    block = line.block_size or sku.default_block_size
    if block is not None:
        full, rest = divmod(line.quantity, Decimal(block))
        if full + (1 if rest else 0) > MAX_UNITS_PER_LINE:
            raise ProblemError(
                f"At most {MAX_UNITS_PER_LINE} packs per line",
                status=422,
                code="TOO_MANY_UNITS",
                extras={"max": MAX_UNITS_PER_LINE},
            )
        sizes = [Decimal(block)] * int(full) + ([rest] if rest else [])
    first = await posting.next_numbers("pack", len(sizes))
    for n, size in enumerate(sizes):
        pack = await posting.new_pack(sku, first + n, size)
        item = await posting.new_item(
            sku.id,
            "expiry_group",
            (await posting.codes()).group_code(pack.code, 1),
            pack_id=pack.id,
            expiry_date=expiry,
        )
        await posting.move(item, facility_id, store_id, None, status, size, posting.arrival_kind)  # type: ignore[arg-type]


# --- quality control -----------------------------------------------------------------------------------


async def post_qc(posting: Posting, body: QcTransaction) -> None:
    for line in body.lines:
        facility, store = await posting.position(line.facility_id, line.store_id)
        to_status: QcStatus = "passed" if line.decision == "pass" else "failed"
        ledger_kind = "qc_pass" if line.decision == "pass" else "qc_fail"
        if line.stock_item_id is not None:
            item = await posting.item(line.stock_item_id)
            pending = await posting.holding(item.id, facility.id, store.id, "pending")
            available = Decimal(pending["quantity"]) if pending else ZERO
            if available <= 0:
                raise Conflict("Nothing of this stock is waiting for QC here", code="NOTHING_PENDING_QC")
            quantity = line.quantity if line.quantity is not None else available
            posting.check_quantity(await posting.catalog.sku(item.sku_id), quantity)
            if quantity > available:
                raise insufficient(available, quantity, item)
            await posting.move(item, facility.id, store.id, "pending", to_status, quantity, ledger_kind)
            continue
        rows = (
            await posting.session.execute(
                text(
                    "SELECT h.stock_item_id, h.quantity FROM inventory.holdings h "
                    "JOIN inventory.stock_items i ON i.tenant_id = h.tenant_id AND i.id = h.stock_item_id "
                    "WHERE h.tenant_id = :t AND i.pack_id = :p AND h.facility_id = :f AND h.store_id = :s "
                    "AND h.qc_status = 'pending' AND h.quantity > 0 ORDER BY i.unit_index NULLS FIRST, i.code"
                ),
                {"t": posting.tenant, "p": line.pack_id, "f": facility.id, "s": store.id},
            )
        ).all()
        if not rows:
            raise Conflict("Nothing in this pack is waiting for QC here", code="NOTHING_PENDING_QC")
        for item_id, quantity in rows:
            item = await posting.item(item_id)
            await posting.move(
                item, facility.id, store.id, "pending", to_status, Decimal(quantity), ledger_kind
            )


# --- consumption ---------------------------------------------------------------------------------------


async def post_consumption(posting: Posting, body: ConsumptionTransaction) -> None:
    for line in body.lines:
        await _take_passed(posting, line, "consumption")


async def _take_passed(posting: Posting, line: ConsumptionLine, ledger_kind: str) -> Item:
    """QC-passed, usable stock leaves its position, from its reservation first when one is named."""
    item = await posting.item(line.stock_item_id)
    facility, store = await posting.position(line.facility_id, line.store_id)
    posting.check_quantity(await posting.catalog.sku(item.sku_id), line.quantity)
    posting.check_usable(item, store, posting.today)
    holding = await posting.holding(item.id, facility.id, store.id, "passed")
    if holding is None or Decimal(holding["quantity"]) == 0:
        await _explain_unreleased(posting, item, facility.id, store.id)
    assert holding is not None
    from_reserved = ZERO
    if line.reservation_id is not None:
        reservation = await _reservation(posting, line.reservation_id)
        if reservation["holding_id"] != holding["id"] or reservation["status"] != "active":
            raise Conflict("The reservation does not cover this stock", code="RESERVATION_MISMATCH")
        from_reserved = min(line.quantity, Decimal(str(reservation["open_quantity"])))
        await _reduce_reservation(posting, reservation, from_reserved, closed_as="consumed")
    await posting.move(
        item,
        facility.id,
        store.id,
        "passed",
        None,
        line.quantity,
        ledger_kind,
        from_reserved=from_reserved,
    )
    return item


# --- dispatch ------------------------------------------------------------------------------------------


async def post_dispatch(posting: Posting, body: DispatchTransaction) -> None:
    for line in body.lines:
        item = await _take_passed(posting, line, "dispatch")
        await posting.session.execute(
            text(
                "INSERT INTO inventory.dispatch_lines (tenant_id, id, transaction_id, stock_item_id, sku_id, "
                "facility_id, store_id, quantity, customer_id, customer_code, customer_name, "
                "customer_order_id, customer_order_number, document_type, document_id, document_number, "
                "dispatched_at) VALUES (:t, :id, :tx, :item, :sku, :f, :s, :q, :c, :cc, :cn, :o, :on, "
                ":dt, :di, :dn, :at)"
            ),
            {
                "t": posting.tenant,
                "id": uuid4(),
                "tx": posting.transaction_id,
                "item": item.id,
                "sku": item.sku_id,
                "f": line.facility_id,
                "s": line.store_id,
                "q": line.quantity,
                "c": body.customer_id,
                "cc": body.customer_code,
                "cn": body.customer_name,
                "o": body.customer_order_id,
                "on": body.customer_order_number,
                "dt": body.document_type,
                "di": body.document_id,
                "dn": body.document_number,
                "at": posting.occurred_at,
            },
        )


async def _explain_unreleased(posting: Posting, item: Item, facility_id: UUID, store_id: UUID) -> None:
    states = {
        row["qc_status"]
        for row in await posting.holdings_of(item.id)
        if row["facility_id"] == facility_id and row["store_id"] == store_id
    }
    if "pending" in states:
        raise Conflict("This stock has not passed QC yet", code="QC_PENDING", extras={"code": item.code})
    if "failed" in states:
        raise Conflict("This stock failed QC", code="QC_FAILED", extras={"code": item.code})
    raise insufficient(ZERO, ZERO, item)


async def _reduce_reservation(
    posting: Posting, reservation: dict[str, object], quantity: Decimal, *, closed_as: str
) -> None:
    open_quantity = Decimal(str(reservation["open_quantity"])) - quantity
    status = "active" if open_quantity > 0 else closed_as
    await posting.session.execute(
        text(
            "UPDATE inventory.reservations SET open_quantity = :o, status = :s, "
            "closed_at = CASE WHEN :s = 'active' THEN NULL ELSE now() END WHERE tenant_id = :t AND id = :i"
        ),
        {"o": open_quantity, "s": status, "t": posting.tenant, "i": reservation["id"]},
    )
    item = await posting.item(reservation["stock_item_id"])  # type: ignore[arg-type]
    posting.reservations.append(
        ReservationOut(
            id=reservation["id"],
            stock_item_id=item.id,
            code=item.code,
            sku_id=item.sku_id,
            facility_id=reservation["facility_id"],
            store_id=reservation["store_id"],
            quantity=Decimal(str(reservation["quantity"])),
            open_quantity=open_quantity,
            status=status,
            document_type=str(reservation["document_type"]),
            document_id=reservation["document_id"],
            expiry_date=item.expiry_date,
        )
    )


# --- adjustment ----------------------------------------------------------------------------------------


async def post_adjustment(posting: Posting, body: AdjustmentTransaction) -> None:
    for line in body.lines:
        item = await posting.item(line.stock_item_id)
        facility, store = await posting.position(line.facility_id, line.store_id)
        posting.check_quantity(await posting.catalog.sku(item.sku_id), abs(line.delta))
        if line.expected is not None:
            held = await posting.holding(item.id, facility.id, store.id, line.qc_status)
            current = Decimal(held["quantity"]) if held else ZERO
            if current != line.expected:
                raise Conflict(
                    "The stock changed after it was counted",
                    code="STOCK_CHANGED",
                    extras={"code": item.code, "expected": str(line.expected), "current": str(current)},
                )
        if line.delta > 0:
            if item.kind == "serial_item":
                on_hand = sum((Decimal(r["quantity"]) for r in await posting.holdings_of(item.id)), ZERO)
                if on_hand + line.delta > 1:
                    raise Conflict(
                        "A serial unit exists once", code="SERIAL_QUANTITY", extras={"code": item.code}
                    )
            await posting.move(item, facility.id, store.id, None, line.qc_status, line.delta, "adjustment")
        else:
            await posting.move(item, facility.id, store.id, line.qc_status, None, -line.delta, "adjustment")


# --- serialize on demand (explode a group into units of its pack) ---------------------------------------


async def post_serialize(posting: Posting, body: SerializeTransaction) -> None:
    for line in body.lines:
        group = await posting.item(line.stock_item_id)
        sku = await posting.catalog.sku(group.sku_id)
        if group.kind != "expiry_group" or sku.tracking_mode != "serialized_item" or group.pack_id is None:
            raise Conflict(
                "Only packs of serialized SKUs that get unit codes on demand can be serialized",
                code="NOT_SERIALIZABLE",
                extras={"code": group.code},
            )
        facility, store = await posting.position(line.facility_id, line.store_id)
        last = (
            await posting.session.execute(
                text(
                    "SELECT coalesce(max(unit_index), 0) FROM inventory.stock_items "
                    "WHERE tenant_id = :t AND pack_id = :p"
                ),
                {"t": posting.tenant, "p": group.pack_id},
            )
        ).scalar_one()
        pack_code = (
            await posting.session.execute(
                text("SELECT code FROM inventory.packs WHERE tenant_id = :t AND id = :p"),
                {"t": posting.tenant, "p": group.pack_id},
            )
        ).scalar_one()
        codes = await posting.codes()
        for index in range(int(last) + 1, int(last) + line.quantity + 1):
            unit = await posting.new_item(
                sku.id,
                "serial_item",
                codes.unit_code(pack_code, index),
                pack_id=group.pack_id,
                unit_index=index,
                expiry_date=group.expiry_date,
                received_at=group.received_at,
                manufacture_date=group.manufacture_date,
            )
            await posting.move(
                group,
                facility.id,
                store.id,
                line.qc_status,
                line.qc_status,
                Decimal(1),
                "serialize",
                to_item=unit,
            )


# --- reservations --------------------------------------------------------------------------------------


async def post_reserve(posting: Posting, body: ReserveTransaction) -> None:
    for line in body.lines:
        if line.stock_item_id is not None:
            assert line.facility_id is not None and line.store_id is not None
            picks = [(line.stock_item_id, line.facility_id, line.store_id, line.quantity)]
        else:
            assert line.sku_id is not None
            preview = await allocate(
                posting.session,
                posting.principal,
                posting.catalog,
                PreviewIn(
                    sku_id=line.sku_id,
                    quantity=line.quantity,
                    strategy=line.strategy,
                    facility_id=line.facility_id,
                    store_id=line.store_id,
                ),
            )
            if preview.shortage > 0:
                raise insufficient(preview.allocatable, line.quantity)
            picks = [(p.stock_item_id, p.facility_id, p.store_id, p.quantity) for p in preview.picks]
        for item_id, facility_id, store_id, quantity in picks:
            await _reserve(posting, body, item_id, facility_id, store_id, quantity)


async def _reserve(
    posting: Posting,
    body: ReserveTransaction,
    item_id: UUID,
    facility_id: UUID,
    store_id: UUID,
    quantity: Decimal,
) -> None:
    item = await posting.item(item_id)
    facility, store = await posting.position(facility_id, store_id)
    posting.check_quantity(await posting.catalog.sku(item.sku_id), quantity)
    posting.check_usable(item, store, posting.today)
    holding = await posting.holding(item.id, facility.id, store.id, "passed")
    if holding is None or Decimal(holding["quantity"]) == 0:
        await _explain_unreleased(posting, item, facility.id, store.id)
    assert holding is not None
    free = Decimal(holding["quantity"]) - Decimal(holding["reserved"])
    if quantity > free:
        raise insufficient(free, quantity, item)
    await posting.session.execute(
        text(
            "UPDATE inventory.holdings SET reserved = reserved + :q, updated_at = now() "
            "WHERE tenant_id = :t AND id = :i"
        ),
        {"q": quantity, "t": posting.tenant, "i": holding["id"]},
    )
    reservation_id = uuid4()
    assert body.document_type is not None and body.document_id is not None
    await posting.session.execute(
        text(
            "INSERT INTO inventory.reservations (tenant_id, id, holding_id, stock_item_id, sku_id, "
            "facility_id, store_id, quantity, open_quantity, status, document_type, document_id, "
            "transaction_id) "
            "VALUES (:t, :id, :h, :i, :sku, :f, :s, :q, :q, 'active', :dt, :di, :tx)"
        ),
        {
            "t": posting.tenant,
            "id": reservation_id,
            "h": holding["id"],
            "i": item.id,
            "sku": item.sku_id,
            "f": facility.id,
            "s": store.id,
            "q": quantity,
            "dt": body.document_type,
            "di": body.document_id,
            "tx": posting.transaction_id,
        },
    )
    posting.reservations.append(
        ReservationOut(
            id=reservation_id,
            stock_item_id=item.id,
            code=item.code,
            sku_id=item.sku_id,
            facility_id=facility.id,
            store_id=store.id,
            quantity=quantity,
            open_quantity=quantity,
            status="active",
            document_type=body.document_type,
            document_id=body.document_id,
            expiry_date=item.expiry_date,
        )
    )


async def post_release(posting: Posting, body: ReleaseTransaction) -> None:
    for line in body.lines:
        reservation = await _reservation(posting, line.reservation_id)
        facility = await posting.catalog.facility(reservation["facility_id"])  # type: ignore[arg-type]
        posting.principal.require_facility(facility.path)
        if reservation["status"] != "active":
            raise Conflict("This reservation is no longer open", code="RESERVATION_CLOSED")
        open_quantity = Decimal(str(reservation["open_quantity"]))
        quantity = line.quantity if line.quantity is not None else open_quantity
        if quantity > open_quantity:
            raise insufficient(open_quantity, quantity)
        await posting.session.execute(
            text(
                "UPDATE inventory.holdings SET reserved = reserved - :q, updated_at = now() "
                "WHERE tenant_id = :t AND id = :i"
            ),
            {"q": quantity, "t": posting.tenant, "i": reservation["holding_id"]},
        )
        await _reduce_reservation(posting, reservation, quantity, closed_as="released")
