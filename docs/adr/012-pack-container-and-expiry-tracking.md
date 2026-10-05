# ADR-012: Pack is a container; expiry on unit or expiry group

## Status

Accepted (design) — decided 2026-10-05 (planning Q8 = C′, Q8b, Q8c)

## Context

Suppliers deliver packs (e.g. 50 units) with a single supplier QR. Units inside one pack can have different expiry dates. The earlier model stored expiry only on lots, so FEFO could not be correct for mixed-expiry packs, and a pack-level quantity with one expiry was invalid.

Supplier QR formats vary per supplier. The supplier QR is unique per pack.

## Decision

1. A **Pack** is a physical container. A pack may have one expiry (uniform) or several (mixed), but expiry and quantity are never the pack's own source of truth; they are stored on its contents and the pack shows a derived `expiry_summary` (`uniform|mixed|none`). A uniform pack is just one expiry group (or units sharing one date), so allocation has no special case.
2. Expiry lives on the consumable unit:
   - `serialized_item` SKUs: each `SerialItem` has its own `expiry_at` and QR (`{base}-1…-N`, minted at receive or on demand via `serialize_on`).
   - `expiry_group` SKUs: the pack is split into `ExpiryGroup` rows (quantity + `expiry_at`); consumed by quantity, FEFO across groups.
   - `lot_quantity` SKUs: no pack tracking; lot-level expiry.
3. SKU `tracking_mode` selects the behaviour (by-SKU policy).
4. QC may pass or fail part of a pack (by unit or group).
5. The supplier QR is stored as a **pack alias**, `UNIQUE (tenant_id, supplier_id, code)`. Re-receiving a known code is blocked as a duplicate (supervisor override with reason).
6. Each supplier has a **SupplierQrProfile** with parser `opaque` (default), `url_template`, `gs1`, or `regex`. Parsed lot/expiry only pre-fills receiving; the operator confirms. The raw scan string is always stored.
7. FEFO/FIFO allocation operates on units/groups, never on the pack as a whole.

## Consequences

- New tables/columns: `inventory.expiry_groups`, `serial_items.expiry_at`, `expiry_group_id` on ledger and reservations, SKU `serialize_on`.
- Receiving UI defaults to "all same expiry" (one group); if the supplier QR profile yields an expiry it pre-fills that single date, otherwise the operator enters it. The operator can then choose "split into groups" or, for serialized SKUs, override individual units.
- Bulk groups that are physically mixed cannot be picked by expiry; operators must keep groups separable (or print group labels).
- Property tests required: FEFO across groups, partial QC on a pack, supplier-alias uniqueness, suffix explosion.
- Implemented by task P2-Q03a (supplier QR profiles) and the inventory/QR service tasks.
