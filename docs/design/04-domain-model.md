# 04 — Domain Model

## 1. Bounded contexts

| Context | Responsibility |
|---------|----------------|
| **Platform** | Tenant, branding, locale, feature flags |
| **Catalog** | Facilities, SKUs, UoM, categories, QR/QC policies |
| **Inventory** | Stock balances, lots, serials/packs, reservations, allocation, ledger, QC hold |
| **Workflow** | Documents: receipt, QC inspection, issue, transfer, cycle count |
| **Identity** | Users, roles, warehouse scopes (Keycloak + app profile) |
| **QR** | Block and item identity minting, resolution, scan actions, label payloads |

## 2. Core entities

### 2.1 Platform

**Tenant**  
Id, code, display name, status (`active`/`suspended`), default locale, default timezone.

**TenantBranding**  
Product display name, company name, logo object key, favicon key, theme tokens (CSS variables JSON), support URL, QR URI scheme prefix.

**FeatureFlag**  
Key, tenant override, enabled bool.

### 2.2 Catalog

**Facility**  
Id, tenant_id, code, name, type (`site` | `warehouse` | `zone` | `bin`), parent_id, timezone, status.

**Sku**  
Id, tenant_id, sku_code, name, description, category,  
tracking_mode (`lot_quantity` | `serialized_item` | `expiry_group`),  
serialize_on (`receive` | `demand`; only for `serialized_item` — when `{base}-N` unit codes are minted),  
base_uom_id, shelf_life_days (optional),  
`default_block_size` (nullable int — e.g. 20, 50),  
`requires_qc` (bool, default true for inbound),  
`re_qc_on_transfer` (bool), status.

**UnitOfMeasure**  
Id, tenant_id, code (`EA`, `KG`, …), name.

**ReorderPolicy** (Release 1 optional / Release 2 default for planners)  
Sku_id, facility_id, min_qty, reorder_qty, max_qty.

### 2.3 Inventory

**Lot**  
Id, tenant_id, sku_id, facility_id, lot_code, quantity_on_hand, quantity_reserved,  
quantity_pending_qc, quantity_qc_failed, expiry_at, received_at, status.

**SerialItem** (unit identity)  
Id, tenant_id, sku_id, facility_id,  
base_item_code,           -- e.g. ITEM-10042  
unit_index,               -- 1..N when exploded from a set; null if standalone  
serial_number,            -- unique; typically `{base_item_code}-{unit_index}` when from set  
qr_identity_id,  
pack_id (nullable FK to Pack/Block),  
qc_status (`pending` | `passed` | `failed`),  
status (`received` | `available` | `reserved` | `consumed` | `quarantined` | `in_transit` | `rejected`),  
**expiry_at** (nullable; per unit — units in the same pack may differ),  
received_at, qc_checked_at, qc_checked_by.

**Pack / Block** (physical **container**, not an expiry-bearing stock unit)  
Id, tenant_id, sku_id, facility_id, base_item_code, block_size (e.g. 20/50),  
qr_identity_id (block QR),  
qc_status, status.  
A pack may carry **two identities**: the supplier's QR/barcode (external, scoped to `tenant + supplier`, stored as an alias, never regenerated) and optionally an internal QR we print (needed for sub-labels or per-unit codes). Scanning either resolves to the same pack.  
Supplier QR formats vary, so each supplier has a **SupplierQrProfile** (`parser`: `opaque` | `url_template` | `gs1` | `regex`); parsed lot/expiry only pre-fill receiving and are operator-confirmed. Supplier codes are unique per pack: `UNIQUE (tenant_id, supplier_id, code)`; re-receiving a known code is rejected as a duplicate (supervisor override with reason).  
A pack **may or may not have a single expiry**. Expiry is always stored on the consumable unit (`SerialItem`) or `ExpiryGroup` (below), never as the source of truth on the pack. The pack exposes a **derived** `expiry_summary`:
- `uniform` — all units/groups share one date (common case; pack shows that date),
- `mixed` — dates differ (pack shows earliest date and the count of distinct dates),
- `none` — SKU has no shelf life.  
Pack-level `quantity_remaining` is likewise derived, never the source of truth.  
A uniform pack is simply an `expiry_group` pack with **one** group (or serialized units sharing one date), so no special case exists in allocation code.

**ExpiryGroup** (sub-lot inside a pack, for bulk/non-serialized SKUs)  
Id, tenant_id, pack_id, sku_id, facility_id, group_code (e.g. `{base}-G1`),  
quantity, quantity_remaining, **expiry_at**, qc_status, qr_identity_id (optional group label).  
Example: pack of 50 = 30 expiring 2027-03-01 + 15 expiring 2027-06-01 + 5 expiring 2027-09-01 → three groups. FEFO allocates across groups by `expiry_at`.

**Reservation**  
Id, tenant_id, sku_id, facility_id, lot_id/serial_id/pack_id, quantity, reason_ref (issue_id), expires_at, status.

**StockLedgerEntry** (immutable)  
Id, tenant_id, occurred_at, sku_id, facility_id, lot_id?, serial_id?, pack_id?,  
direction (`in`|`out`), quantity,  
kind (`receipt`|`qc_pass`|`qc_fail`|`consumption`|`return`|`transfer_out`|`transfer_in`|`adjustment`|`reserve`|`release`),  
document_type, document_id, actor_user_id, idempotency_key (unique per tenant), correlation_id, metadata JSON.

**BalanceProjection**  
tenant_id, sku_id, facility_id →  
on_hand, pending_qc, qc_failed, reserved, **available**, in_transit, quarantined.  
Updated in same TX as ledger write.

**Availability invariant**

```text
available = QC-cleared on-hand − reserved
         (pending_qc and qc_failed are never part of available)
```

Departments may consume **available** only.

### 2.4 Workflow documents

**InboundReceipt**  
Header: status (`draft`|`posted`|`cancelled`), source_ref (PO/ASN), facility_id, actor.  
Lines: sku, qty, lot_code?, pack/block defs, serials[], expiry?, putaway_facility_id.  
Posting places qty into **pending_qc** (unless SKU `requires_qc=false`).

**QualityInspection**  
Header: status (`open`|`passed`|`failed`|`cancelled`), facility_id, receipt_id?, actor.  
Lines: target pack/serial/lot qty, decision, reason_code?, notes.  
Pass → move pending_qc → available (ledger `qc_pass`).  
Fail → pending_qc → qc_failed/rejected (ledger `qc_fail`).

**StockIssue**  
Header: status (`draft`|`pending_approval`|`approved`|`fulfilled`|`partial`|`cancelled`|`returned`),  
cost_object / department?, source_facility scope, allocation_strategy (`fefo`|`fifo`).  
Lines: sku, requested_qty, fulfilled_qty.  
Allocations: only QC-passed lots/serials/packs.

**TransferOrder**  
Status (`draft`|`shipped`|`in_transit`|`received`|`cancelled`), from_facility, to_facility, lines.  
On receive: if `re_qc_on_transfer`, stock returns to pending_qc at destination.

**CycleCountSession**  
Status, facility scope, lines counted vs system qty, variance adjustments (approved).

### 2.5 QR

**QrIdentity**  
Id, tenant_id, value (unique per tenant),  
kind (`sku` | `item` | `block` | `document` | `location`),  
target_type, target_id, pack_id?, unit_index?, active, created_at.

Payload format uses TenantBranding.`qr_uri_scheme` — never a hardcoded product string.

#### Block vs item QR

| Kind | Represents | Scan can act on |
|------|------------|-----------------|
| `block` | Pack/set of N units (20, 50, …) | Entire block (receive / QC / transfer / consume) when allowed |
| `item` | Single unit | That unit only |

#### Suffix generation rule (per-item QRs in a set)

When a set/block of size **N** requires individual item QR codes:

1. Take the **base item code** `B` (e.g. `ITEM-10042`).  
2. For `i` in `1..N`, mint identity value / serial: **`B-i`** → `B-1`, `B-2`, `B-3`, … `B-N`.  
3. Persist one `QrIdentity` + `SerialItem` (or equivalent) per suffix.  
4. Optionally also mint one `block` QR linked to the Pack with `block_size = N`.

Example: set of 3 → QR codes for `ITEM-10042-1`, `ITEM-10042-2`, `ITEM-10042-3` (+ optional block QR).

## 3. Key workflows

### 3.1 Receive stock

```text
Create draft receipt → add lines (lot / block / serials) → post or scan "Mark received"
  → ledger receipt IN
  → balances: on_hand ↑, pending_qc ↑ (if requires_qc)
  → available unchanged for that qty
  → mint block QR and/or item QRs with -1..-N suffixes as configured
```

### 3.2 Quality check (gate)

```text
Scan QR or open QC document → Mark quality checked (pass|fail)
  → pass: pending_qc ↓, available ↑, qc_status=passed, ledger qc_pass
  → fail: pending_qc ↓, qc_failed ↑, status=rejected/quarantined, ledger qc_fail
  → only passed stock is allocatable to departments
```

### 3.3 Consume (FEFO/FIFO)

```text
Create issue (draft) → allocation preview (QC-cleared available only)
  → approve if required → fulfill (UI or scan "Mark consumed")
  → reserve → ledger OUT → update lots/serials/packs
```

### 3.4 Transfer

```text
Create transfer → ship (UI or scan "Mark transferred")
  → ledger transfer_out; status in_transit
Receive at destination (scan "Mark received")
  → ledger transfer_in
  → if re_qc_on_transfer: pending_qc at destination; else keep qc passed
```

### 3.5 QR scan actions

```text
Scan/enter value → qr.resolve
  → return kind (item|block|…) + status + allowed_actions[]
  → operator confirms: received | transferred | quality_checked | consumed
  → workflow/inventory command with Idempotency-Key
```

### 3.6 Cycle count

```text
Open session → record counted qty → variance → approval → adjustment ledger
```

## 4. Allocation rules

| Strategy | Sort key | Tie-break |
|----------|----------|-----------|
| FEFO | `expiry_at` ASC NULLS LAST | `received_at` ASC, `lot_id` |
| FIFO | `received_at` ASC | `lot_id` |

Constraints:

- Only **QC-cleared available** qty is allocatable.  
- Pending QC, failed QC, quarantine, and in-transit are excluded.  
- Soft allocate for preview; hard allocate/reserve on approve/fulfill per config.  
- Shortage: return `allocatable_qty` < requested; UI must confirm partial.  
- Block consume: decided by SKU `tracking_mode` (Q8 = C′): `serialized_item` → consume per unit QR; `expiry_group` → consume by quantity from groups; `lot_quantity` → no packs. FEFO/FIFO always operates on **units or expiry groups**, never on the pack as a whole, because units in one pack can have different expiry.
- Scanning a block QR to consume N must resolve to concrete units/groups by FEFO (earliest `expiry_at` first) and show the operator exactly which ones.

## 5. Invariants

1. Ledger entries are append-only; corrections are compensating entries.  
2. Every stock mutation has `idempotency_key` unique per tenant.  
3. `available` never includes pending_qc or qc_failed.  
4. Departments cannot consume stock until QC pass (when `requires_qc`).  
5. Serialized/unit qty is 1; pack quantity is derived from its units/expiry groups.  
5a. A pack's expiry is never stored on the pack; every consumable unit/group has its own `expiry_at` (nullable if SKU has no shelf life). The pack's `expiry_summary` (`uniform|mixed|none`) is derived.  
5b. Units/groups in one pack may have independent QC outcomes (partial pass/fail) and independent expiry.  
6. Item codes in a set are `{base}-1` … `{base}-N` with unique QR each.  
7. Cross-tenant references are forbidden.  
8. Facility parent chain stays within one tenant and forms a tree.

## 6. Ubiquitous language

| Term | Meaning |
|------|---------|
| Facility | Any node in location hierarchy |
| On-hand | Physically present quantity |
| Pending QC | Received but not cleared for department use |
| Available | QC-cleared on-hand minus reserved |
| Block / pack | Set of N units sharing an optional block QR |
| Item QR | Per-unit code, often `{base}-{index}` |
| Allocation | Selection of QC-cleared lots/serials/packs for demand |
| Document | Workflow header that authorizes ledger posts |
| Cost object / department | Consumer of cleared stock |

## Related

- [Personas & journeys](01-vision-and-scope.md)
- [Data Model](05-data-model.md)
- [API Design](06-api-design.md)
