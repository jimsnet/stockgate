# 04 — Domain Model

## 1. Bounded contexts

| Context | Responsibility |
|---------|----------------|
| **Platform** | Tenant, branding, locale, feature flags |
| **Catalog** | Facilities (physical locations), **Stores** (custody/ownership units), SKUs, UoM, categories, QR/QC policies |
| **Inventory** | Stock balances, lots, serials/packs, reservations, allocation, ledger, QC hold |
| **Workflow** | Documents: receipt, QC inspection, issue, transfer, stock correction, dispatch |
| **Commerce** | Purchase orders, supplier bills, payments, customer orders, sales invoices, tax, e-invoice and e-way bill (`svc-commerce`) |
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
Id, tenant_id, code, name, type (`site` | `warehouse` | `zone` | `rack` | `bin`), parent_id, timezone, status.  
A Facility answers **where** stock physically is. Any node of the tree can hold stock (a rack or bin is a valid location).

**Store** (custody / ownership unit)  
Id, tenant_id, code, name, `kind` (tenant-defined code, seeded with `storehouse`, `production_store`, `production_floor`, `stockyard`, `archive`), `department_id?`, `allocatable` (bool; false for archive-like stores), status.  
Kinds and the stores themselves are **tenant configuration**, not code. Moving stock back out of a non-allocatable (archive) store is allowed for a supervisor with a mandatory reason (decision Q26).  
A Store answers **who holds / is accountable for** the stock. The same physical rack can hold stock of different stores, and one store can span several locations. Examples: storehouse → production-store, production-store ⇄ production-floor, stockyard/storehouse → archived store.  
Stock is always held at a position **(facility, store)**; every tenant has a default store so single-owner deployments never have to think about stores.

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
Id, tenant_id, occurred_at, sku_id, facility_id, **store_id**, lot_id?, serial_id?, pack_id?,  
direction (`in`|`out`), quantity,  
kind (`receipt`|`qc_pass`|`qc_fail`|`consumption`|`return`|`transfer_out`|`transfer_in`|`adjustment`|`reserve`|`release`),  
document_type, document_id, actor_user_id, idempotency_key (unique per tenant), correlation_id, metadata JSON.

**BalanceProjection**  
tenant_id, sku_id, facility_id, **store_id** →  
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
Status (`draft`|`shipped`|`in_transit`|`received`|`cancelled`), lines,  
`from_facility_id`, `to_facility_id`, `from_store_id`, `to_store_id`, `route_id`, reason.  
**Kind is derived** from what changes (the user never picks it):

| Kind | Location | Store | Typical example |
|------|----------|-------|-----------------|
| `relocation` | changes | same | Rack A1 → rack B3 in the same warehouse; warehouse X → warehouse Y of the same owner |
| `custody` | same | changes | Storehouse hands stock to the production store without moving it; production-floor returns surplus to production-store |
| `relocation_custody` | changes | changes | Storehouse → production-floor; stockyard → archive store in another building |

A transfer to a Store with `allocatable=false` (archive) is a custody transfer that also removes the stock from availability.  
Every transfer is **two-step** (decision Q25), whatever its kind: ship → in transit → receive. A rack-to-rack move is the same flow with a short in-transit time; the receiving side always confirms.  
Statuses: `draft` → `shipping` (ship requested, waiting for inventory to confirm) → `in_transit` → `receiving` → `received`; side exits `cancelled` (draft only) and `failed` (inventory refused, e.g. insufficient available stock). The `shipping` and `receiving` states exist because the posting is done by the inventory service reacting to Kafka events (see §3.4), not by a synchronous call.  
On receive: if `re_qc_on_transfer` and the route says `re_qc`, stock returns to pending_qc at the destination; otherwise QC state is carried over.

**TransferRoute** (tenant configuration; replaces any hard-coded from/to rules)  
Id, tenant_id, code, name, source selector `{store_kind? | store_id? | facility_id?}`, destination selector (same shape), `requires_approval_role?`, `re_qc` (bool), `allow_reverse` (bool), `enabled`.  
A transfer can only be created along an enabled route that matches its source and destination, so the system ships with *no* fixed pairs: a tenant defines "storehouse → production_store", "production_floor ⇄ production_store", "* → archive" etc., or a catch-all route for rack-to-rack inside a warehouse. Seed routes are provided as editable templates, not code.

**CycleCountSession**  
Status, facility scope, lines counted vs system qty, variance adjustments (approved).

**Dispatch** (delivery note, `DN-…`)  
Header: customer_order_id, facility_id, store_id, transport (mode, vehicle, transporter, distance), status.  
Lines: order line, sku, quantity; allotted stock items (FEFO) and what actually left.  
Statuses: `draft` → `reserving` → `ready` → `dispatching` → `dispatched`; `releasing` → `cancelled` before it leaves.  
Dispatching posts the inventory `dispatch` transaction (stock leaves the tenant; picking is by scan). Only goods of a
confirmed customer order are dispatched, never more than the order line still has open.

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

### 2.6 Commerce

Commerce owns money and tax; it never touches stock. Stock still moves only through workflow documents
(receipt, dispatch, production issue), linked to commerce documents by id. Commerce keeps read copies of the
catalog (SKUs, UoMs, suppliers, customers, facilities) and of the tenant's country and base currency.

**Customer** (catalog)  
Id, tenant_id, code, name, tax_id (GSTIN), billing and shipping address with region (state), credit_limit,
payment_terms_days, currency, status. Suppliers, SKUs and facilities gain the same commercial fields:
tax_id and region (supplier, facility), `tax_category` and HSN/SAC code (SKU). Each facility with a tax_id is a
GST registration (the invoice series and the e-invoice settings are per facility).

**TenantProfile**  
Legal name, country (selects the tax regime) and base currency; amounts in another currency carry an exchange rate.

**CommerceSettings** (per tenant)  
po_approval_threshold, over_receipt_tolerance_pct, price_tolerance_pct, order_approval_required,
allow_self_approval, default_payment_terms_days, fiscal_year_start_month (4 = April for India), document
prefixes and an invoice prefix per facility.

**TaxRegime** (data, not code)  
One per country, seeded from a built-in pack (India GST) and edited by administrators:

| Part | Meaning |
|------|---------|
| Category | Code and name (e.g. `GST18`, `EXEMPT`) with **dated rates** (a rate change applies from a date on) |
| Component | How a rate splits by place of supply: `intra_region` (CGST + SGST), `inter_region` (IGST), `always` |
| Region | The states addresses may name, with their GST state codes |

Place of supply is `intra` when seller (facility) and buyer (customer or supplier) are in the same region, else
`inter`. Tax is computed per line and per component, rounded half up to the cent; the regime also says how
invoice totals are rounded.

**PurchaseOrder** (`PO-…`)  
Header: supplier, facility (deliver to), currency and rate, expected date, terms, place, totals.  
Lines: sku, quantity, unit_price, tax_category, tax per component; received, accepted, rejected and billed quantity.  
Statuses: `draft` → `submitted` → `approved` → `sent` → `partially_received` → `received` → `closed`;
side exits `short_closed`, `cancelled`. Approval is needed only above `po_approval_threshold` (base currency;
0 = every order).

**SupplierBill** (`BILL-…`, the supplier's invoice)  
Header: purchase_order, supplier invoice number and date, due date, totals.  
Lines: order line, quantity, unit_price, tax_category; `match_status` per line.  
Statuses: `draft` → `matched` | `exception` → `approved` → `partially_paid` → `paid`; `cancelled` before any payment.

**Payment** (`PAY-…` made, `RCPT-…` received)  
direction `out` (to a supplier) or `in` (from a customer), party, date, method, amount, currency, reference,
status (`posted` | `cancelled`). **PaymentAllocation** links part of it to a supplier bill or a sales invoice; the
rest stays on account.

**CustomerOrder** (`SO-…`)  
Header: customer, facility, currency and rate, requested date, place, totals, credit check result.  
Lines: sku, quantity, unit_price, tax_category, `mode` (`from_stock` | `make`); reserved, made, dispatched and
invoiced quantity; the production issue raised for a `make` line.  
Statuses: `draft` → (`submitted` when approval or a credit override is needed) → `confirmed` → `in_progress` →
`ready` → `partially_dispatched` → `dispatched` → `invoiced` → `closed`; `cancelled` until something is dispatched.

**SalesInvoice** (`INV/<fy>/<n>` per facility and financial year)  
Header: customer, facility (seller registration), dispatches billed, invoice date, due date, place of supply,
totals with round-off; e-invoice state (`einvoice_status`, IRN, acknowledgement, signed QR, error).  
Lines: dispatch line, sku, HSN, quantity, unit_price, tax per component.  
Statuses: `draft` → `issued` → `partially_paid` → `paid`; `cancelled` (a draft anytime; an issued invoice only
without payments and without a registered IRN). Issuing assigns the number; the series has no gaps.

**EInvoiceSetting** (per GSTIN)  
provider (`nic_irp` | `gsp`, with gsp_name), mode (`sandbox` | `production`), api_base_url, enabled,
eway_enabled, eway_threshold. Credentials (client id and secret, API user and password, optionally one user per
GSTIN, and NIC's public key) live only in OpenBao under `secret/wms/<env>/einvoice/<tenant>`.

**EInvoiceDelivery** (log)  
kind (`irn` | `eway` | `test`), document, status (`sent` | `failed` | `dead_letter`), portal code and message,
duration. Every call to the portal is recorded.

E-invoice state on an invoice: `not_applicable` (B2C, export without GSTIN, or no registration) →
`not_configured` (switched off: download the JSON and enter the IRN by hand) → `pending` → `registered` |
`failed` → `cancelled`. E-way bill state on a dispatch: `not_applicable` → `not_configured` | `pending` →
`generated` | `failed`.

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

### 3.4 Transfer (relocation, custody hand-over, or both)

```text
workflow  create transfer (from facility+store → to facility+store, reason)
          → matched against enabled TransferRoute (else rejected: no route)
          → kind derived: relocation | custody | relocation_custody
workflow  approve, when the route requires it   → status approved
workflow  ship (UI or scan "Mark transferred")  → status shipping
          → outbox event workflow.posting_requested {transfer_out}   (topic wms.workflow.events)
inventory consumes it → checks availability, posts ledger transfer_out, records the stock in transit
          → outbox event inventory.transfer_shipped  (or inventory.posting_rejected)
workflow consumes it → in_transit  (or back to draft/approved with last_error)
workflow  receive (scan "Mark received")        → status receiving
          → outbox event workflow.posting_requested {transfer_in}
inventory consumes it → posts ledger transfer_in (to destination store/facility)
          → outbox event inventory.transfer_received  (or inventory.posting_rejected)
workflow consumes it → received; stock that arrived pending opens a QC inspection
          (a rejection returns it to in_transit)
  → re-QC only if the route says so; to a non-allocatable store (archive): stock stays
    on-hand but leaves "available"
```

Workflow and inventory never call each other directly (receipts, QC, issues and transfers alike); they only exchange events, and no service contains a hard-coded source/destination list. Handlers are idempotent (event id, and the request's idempotency key), so redelivery cannot post a leg twice. Workflow applies an answer only when it carries the key the document is waiting for. There is no `failed` status: a refused posting returns the document to its previous status with the problem in `last_error`, and the user retries.

Allocation (FEFO/FIFO) for an issue is scoped to the **store(s)** the requesting department may draw from; a production-floor issue draws from the production-floor store, not from the storehouse.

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

### 3.7 Purchase to pay

```text
commerce  draft PO → submit (approve above threshold) → send to supplier
          → outbox commerce.purchase_order_changed      (workflow keeps a copy of open orders)
workflow  receipt names the PO and its lines (over-receipt within tolerance) → post → QC
          → outbox workflow.po_line_progress {received, accepted, rejected per line}
commerce  PO → partially_received → received
commerce  supplier bill against the PO → match (price within tolerance, qty ≤ accepted − billed, same tax)
          → matched | exception (approver overrides with a reason) → approved
commerce  payment made → allocated to approved bills → partially_paid | paid
          → a received PO whose accepted goods are all billed → closed
```

### 3.8 Order to cash

```text
commerce  draft customer order → confirm: price, tax by place of supply, credit check
          → over credit limit or approval required → submitted → approve
          → confirmed → start → outbox commerce.customer_order_changed
workflow  from_stock lines: reserve; make lines: raise a production issue from the SKU's active recipe
          (sub-assembly shortages are reported); output is linked back to the order line
          → outbox workflow.customer_order_progress → commerce: in_progress → ready
workflow  dispatch (DN) for the order → reserve → pick by scan → dispatch (inventory `dispatch`)
          → outbox workflow.dispatch_posted → commerce: partially_dispatched | dispatched,
            dispatch becomes invoiceable; its goods value says whether an e-way bill is needed
commerce  sales invoice for one or more dispatches of one customer and facility → issue (number, freeze)
          → order invoiced → payments received allocated → paid → order closed
```

### 3.9 E-invoice and e-way bill (India)

```text
issue invoice (B2B, seller registered)
  switched off  → einvoice_status not_configured: download the IRP JSON, register on the portal,
                  enter the IRN, acknowledgement and signed QR by hand
  switched on   → pending; outbox command commerce.einvoice_requested (topic wms.commerce.commands)
                  consumer authenticates with OpenBao credentials, posts to the IRP
                  → registered (IRN, signed QR on the print) | failed (portal error, user retries)
                  retryable errors back off and retry; after the last try: dead letter → failed
registered + eway_enabled + dispatch value ≥ eway_threshold → commerce.ewaybill_requested → e-way bill by IRN
  B2C, no IRN or switched off → enter the e-way bill number made on the portal
IRN cancelled on the portal (within 24 hours) → recorded here → invoice may then be cancelled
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
9. Stock position is `(facility, store)`; a transfer must change at least one of them, and source and destination are in the same tenant.  
10. A transfer never creates or destroys stock: out and in legs net to zero per SKU, and QC state, expiry and unit identity (QR) are preserved.
11. Commerce never changes stock; receipts, production issues and dispatches do, through inventory.
12. A supplier bill never claims more of an order line than QC accepted, less what other live bills claim.
13. A dispatch never sends more than its order line has open; an invoice never bills more than its dispatches sent, and two drafts never claim the same goods.
14. An issued invoice is frozen; its number comes from a gap-free series per facility and financial year. Corrections are credit notes (Release 2).
15. Tax on a document line uses the rate active on the document date; changing a rate never changes issued documents.
16. Nobody approves their own purchase order, supplier bill or customer order unless the tenant allows self-approval.
17. Portal credentials are never stored in the database or shown in the UI; they are read from OpenBao when needed.

## 6. Ubiquitous language

| Term | Meaning |
|------|---------|
| Facility | Any node in the physical location hierarchy (site, warehouse, zone, rack, bin) |
| Store | Custody/ownership unit that holds stock (storehouse, production-store, production-floor, stockyard, archive) |
| Relocation / custody transfer | Moves stock to another location / to another store (or both) |
| On-hand | Physically present quantity |
| Pending QC | Received but not cleared for department use |
| Available | QC-cleared on-hand minus reserved |
| Block / pack | Set of N units sharing an optional block QR |
| Item QR | Per-unit code, often `{base}-{index}` |
| Allocation | Selection of QC-cleared lots/serials/packs for demand |
| Document | Workflow header that authorizes ledger posts |
| Cost object / department | Consumer of cleared stock |
| Three-way match | A supplier bill agrees with its purchase order (price, tax) and with what QC accepted (quantity) |
| Place of supply | `intra` (same region: CGST + SGST) or `inter` (different region: IGST) |
| Make line | A customer order line produced to order from the SKU's recipe instead of taken from stock |
| Dispatch / delivery note | Workflow document that sends a customer order's goods out of the tenant |
| IRN | Invoice Reference Number given by India's Invoice Registration Portal (IRP) to a registered e-invoice |
| E-way bill | Permit for moving goods above a value threshold, made from the IRN or entered by hand |

## Related

- [Personas & journeys](01-vision-and-scope.md)
- [Data Model](05-data-model.md)
- [API Design](06-api-design.md)
