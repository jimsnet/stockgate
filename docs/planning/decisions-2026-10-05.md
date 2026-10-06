# Decisions — stakeholder answers (2026-10-05)

Source answers from product owner. Full log also in [tracking-status.md](tracking-status.md).

## Settled decisions

| Q# | Decision |
|----|----------|
| Q1 | Sign-off owner: **you (product owner)**, after gap analysis / this decision pass |
| Q2 | R1 runs on **server Docker** and **local Docker Desktop**; access via `http://localhost` and `https://stockgate.flagestrator.com` |
| Q3 | **Single tenant** per deployment, with **multiple warehouses/locations** |
| Q4 | **D** — Department master (required) + optional WO/reference note |
| Q5 | QC fail: **both** quarantine and return — chosen by QC operator per inspection |
| Q6 | Issue approval: **tenant setting** (configurable) |
| Q7 | Re-QC on transfer: **default off** |
| Q9 | i18n: **full** EN + HI + AR for R1 |
| Q10 | Seed branding: company **Flagestrator**, product placeholder **Stockgate** |
| Q11 | **A** — Poetry + pnpm + Makefile/`just` |
| Q12 | Python packaging: **Poetry** |
| Q13 | **One Postgres**, multiple schemas |
| Q14 | **Keycloak in Compose for all** environments |
| Q15 | OpenBao: **mounted volume** for data + init/root/seal key material (not in git) |
| Q16 | **Single-node Kafka** OK |
| Q17 | **GitHub Actions** |
| Q18 | Images as `.tar.gz` under `release/images/` |
| Q19 | Single primary delivery stream with phase gates |
| Q20 | **Wait** for checklist sign-off before Phase 1 code |
| Q21 | **Desktop and tablet** primary |
| Q22 | Camera scanning: **must-have in R1** |
| Q23 | Offline scan queue: **yes, in R1** |
| Q8 | **C′ — by SKU.** Pack is always a container (no single expiry). `serialized_item` SKUs → per-unit QR + expiry (A′). `expiry_group` SKUs → expiry groups inside the pack, consumed by quantity via FEFO (B′). Supplier QR = pack alias. |
| Q8b | Supplier QR format varies → per-supplier QR profile (`opaque`/`url_template`/`gs1`/`regex`); parsed data only pre-fills, operator confirms |
| Q8c | Supplier QR unique per pack → `UNIQUE (tenant, supplier, code)`; re-receive blocked as duplicate (supervisor override) |

**All questions Q1–Q23 are settled.** Only design-checklist sign-off remains.

> The Q8 option text further below is kept as the historical analysis; **C′ is the decision**.

---

## Q8 examples (same story, three policies)

**Setup (common):**  
Receiving creates pack **BLOCK-100** for base code `ITEM-10042`, quantity **50**, at warehouse WH-01. One **block QR** is printed for the pack. QC will clear the pack (or units) before consumption.

Department **FIN** needs **3** units today (issue + optional note `WO-7781`).

---

### Option A — Explode-first (strict serialization)

**What the system does on receive (or on “Generate unit labels”):**  
Mints 50 item identities and QR labels:

- `ITEM-10042-1`  
- `ITEM-10042-2`  
- …  
- `ITEM-10042-50`  

Block QR still exists and can mean “this whole pack.”

**Day-of consume:**

1. Operator opens issue: Dept **FIN**, qty **3**, note `WO-7781`.  
2. Allocation / pick list shows specific units, e.g. `-1`, `-2`, `-3` (FEFO/FIFO among units).  
3. Operator scans `ITEM-10042-1`, then `-2`, then `-3` → **Mark consumed**.  
4. Remaining on hand: units `-4`…`-50` still available (if QC passed).

**If they scan only the block QR to consume 3:**  
System **rejects** partial consume on block (or forces “explode first”) — you cannot take “any 3 of 50” without naming which serials left.

**Best for:** electronics, serialized assets, warranty, audit “which physical piece left.”

---

### Option B — Qty-on-block (no suffixes until you ask)

**What the system does on receive:**  
Creates **one** pack record: `BLOCK-100` / base `ITEM-10042`, **qty_remaining = 50**.  
**Does not** create `-1`…`-50` unless someone runs “Explode to unit QRs.”

**Day-of consume:**

1. Issue: Dept **FIN**, qty **3**, note `WO-7781`.  
2. Operator scans **block QR** → action **Mark consumed** → enters quantity **3**.  
3. System posts ledger out **3**; `qty_remaining` becomes **47**.  
4. No individual serial history for *which* three physical pieces—only that 3 left the pack.

**Later explode (optional):** Admin/operator can still generate `-1`…`-47` for remaining qty if policy changes.

**Best for:** screws, cable drums, chemicals, bulk bags—where piece-level ID is not required.

---

### Option C — Policy by SKU (recommended)

SKU master has `tracking_mode`. Same warehouse can mix both behaviors.

| SKU example | Mode | Behavior |
|-------------|------|----------|
| `SKU-ROUTER` (router appliances) | `block_then_serialize` or `serialized_item` | Behaves like **A**: receive pack of 10 → mint `RTR-900-1`…`RTR-900-10`; consume by scanning unit QRs |
| `SKU-BOLT-M8` (box of 50 bolts) | `lot_quantity` | Behaves like **B**: one block/lot QR; consume qty 3 from remaining 50→47 |

**Day-of mixed warehouse:**

1. FIN needs 2 routers + 20 bolts.  
2. Routers: scan `RTR-900-4` and `RTR-900-5`.  
3. Bolts: scan bolt-box block QR → qty **20**.  
4. Both post under department **FIN** / note `WO-7781`.

**Best for:** real warehouses that stock both serialized and bulk items (matches domain model).

---

### Quick comparison

| | A | B | C |
|---|---|---|---|
| Labels at receive for pack of 50 | 1 block + 50 unit QRs | 1 block QR | Depends on SKU |
| Consume 3 of 50 | Scan 3 unit codes | Scan block + enter 3 | As per SKU |
| Know exact piece IDs after consume | Yes | No | Yes only for serialized SKUs |
| Label printing cost/time | High | Low | Balanced |

---

## Q8 revised — packs can have mixed expiry (added after owner input)

**New fact:** within a pack of 50, some units have different expiry dates. So a pack **cannot** be tracked as "one quantity with one expiry." FEFO must work on the real expiry of each piece. Design change already applied: the pack is only a **container**; expiry lives on each **unit** or on an **expiry group** (see `04-domain-model.md`, `05-data-model.md`).

This breaks the original **Option B** (single quantity on the block), and changes what A and C mean:

### Revised options

**A′ — Per-unit expiry (every piece has its own QR and expiry)**  
Receive pack of 50 → mint `ITEM-10042-1`…`-50`, each with its own `expiry_at`. Consume 3 → FEFO picks the 3 earliest-expiring units and tells the operator which codes to take.
- Pro: exact traceability; works for physically indistinguishable-looking items because each has a label.
- Con: 50 labels per pack; expiry must be captured per unit (default one date, then override exceptions).

**B′ — Expiry groups inside the pack (qty-based, no per-piece QR)**  
At receive, operator splits the 50 into expiry groups, e.g. `30 @ 2027-03-01`, `15 @ 2027-06-01`, `5 @ 2027-09-01` → groups `ITEM-10042-G1/G2/G3`. Consume 3 → scan block, enter qty 3, FEFO takes from G1 (earliest) automatically.
- Pro: few labels; fast for bulk items.
- Con: the 3 pieces taken are not individually identified. **Physically, groups must be separable** (inner bags / sections / group labels), otherwise the operator cannot actually pick "the earliest expiry" ones.

**C′ — By SKU (recommended)**  
Serialized / high-value SKUs → **A′**. Bulk SKUs → **B′**. Pack is always just a container. Same warehouse can hold both.

### Worked example (pack of 50, mixed expiry; FIN needs 3, `WO-7781`)

| Step | A′ | B′ |
|------|----|----|
| Receive | 50 unit QRs; units 1–30 expire Mar-27, 31–45 Jun-27, 46–50 Sep-27 | 3 groups: G1=30 (Mar-27), G2=15 (Jun-27), G3=5 (Sep-27) |
| QC | Pass all, or fail e.g. units 12 and 13 only (quarantine/return) | Pass all, or fail a whole group (e.g. G2) |
| Consume 3 | System lists `-1,-2,-3`; scan each → consumed | Scan block, qty 3 → 3 deducted from G1 (G1 now 27) |
| After | 47 units available; exact IDs known | 47 qty available: G1=27, G2=15, G3=5 |
| Near-expiry alert | Per unit | Per group |

### Extra rules this implies (applies to all options)

1. A pack can be **partially QC-passed** (some units/groups pass, others fail).  
2. Transfer/consume of a block QR **never** treats the block as one expiry; it resolves to units/groups by FEFO.  
3. Receive UI needs a fast way to enter expiry: "all same date" default + "split into groups" + (A′) per-unit override.  
4. Expired units/groups are excluded from allocation (or flagged), per tenant setting.

### Supplier gives one QR per pack of 50 (owner input)

- That QR is the **pack's external identity**. We store it as a supplier alias (unique per tenant + supplier), not replace it.
- Units inside have **no QR from the supplier**. Per-unit codes (A′) exist only if **we print** them, so A′ costs 50 labels per pack and is justified only for high-value/serialized SKUs.
- Expiry for the units/groups is **entered by the receiving operator** (or imported from ASN/supplier file), unless the supplier QR encodes it (open question Q8b).
- Default workflow becomes: scan supplier QR → pack found/created → operator splits into expiry groups (B′) → optionally print internal group/unit labels.
- Risk: some suppliers reuse one QR across all packs of a product (not unique per pack). Receiving must detect duplicates and force an internal pack label (Q8c).

**Reply with:** `8: A′`, `8: B′`, or `8: C′` (recommended), plus answers to Q8b/Q8c below.

**Q8b (answered): format varies per supplier.**  
Design: a **Supplier QR Profile** per supplier (tenant-admin configurable) with a parser type: `opaque` (default; code is just an ID), `url_template` (extract ID from URL), `gs1` (parse GTIN/lot/expiry AIs 01/10/17), or `regex` (named groups: `code`, `lot`, `expiry`). Parsed lot/expiry only **pre-fill** the receive form; the operator confirms. Unknown suppliers fall back to `opaque`. Raw scanned string is always stored.

**Q8c (answered): unique per pack.**  
Design: alias stored with `UNIQUE (tenant_id, supplier_id, code)`. Scanning an already-received code at receive → blocked as **duplicate** (shows existing pack and status; supervisor can override with reason). Scanning it later for transfer/QC/consume resolves directly to the pack. No forced internal pack label is needed; internal labels are only for groups/units.

**Q8 pick (answered): C′.**  
SKU `tracking_mode` drives behaviour:

| tracking_mode | Pack handling | Expiry lives on | Consume by |
|---------------|---------------|-----------------|------------|
| `serialized_item` | Pack received via supplier QR; units `{base}-1…-N` minted (at receive, or on demand per SKU `serialize_on`) | each unit | scanning unit QR (FEFO suggests which) |
| `expiry_group` | Pack received via supplier QR; operator splits into expiry groups | each group | scan pack QR + qty; FEFO across groups |
| `lot_quantity` | No pack tracking; plain lot with quantity | lot | quantity via FEFO/FIFO |

---

## Q4 / Q11 (recorded)

- **Q4 = D:** Consumption requires selecting a **Department**; optional text for WO/PO/reference.  
- **Q11 = A:** Repo = Poetry (Python) + pnpm (Next.js) + Makefile/`just`.

## Transfers are broader than inter-warehouse (owner clarification, 2026-10-06)

Owner: transfers are not only between warehouses. They also cover moving stock **within one warehouse** (rack to rack, same ownership) and **handing over ownership/custody** between departments or stores (storehouse → production-store, storehouse → production-floor, production-store ⇄ production-floor, stockyard/storehouse → archived store).

Design consequence (see [domain model](../design/04-domain-model.md) §2.2, §2.4, §3.4): location (**Facility**) and custody (**Store**) are separate dimensions; stock sits at `(facility, store)`; transfer *kind* (`relocation` | `custody` | `relocation_custody`) is derived from what changes. Stock issues draw from the store(s) of the requesting department.

Decided by owner on 2026-10-06 (supersedes the "proposed" wording):

| # | Decision |
|---|----------|
| Q24 | **Yes, separate Store entity**, stock keyed by (location, store). Stores, store kinds and the allowed **transfer routes** are **tenant-configurable data**, not code. Workflow and inventory are loosely coupled: they cooperate through Kafka events (`wms.workflow.events` / `wms.inventory.events`), so no service hard-codes sources or destinations |
| Q25 | **Always two-step** (ship then receive), for every kind including rack-to-rack |
| Q26 | **Archive = non-allocatable store, reversible** by a supervisor with a reason |
| Login | **Branded Keycloak login theme** (same look as the app, tenant brand, en/hi/ar + RTL) instead of the plain Keycloak page; see ADR-016 |
## Next step

1. Sign the review checklist in [`../README.md`](../README.md).  
2. Then P0-06 can authorize Phase 1 (per Q20).
