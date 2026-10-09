# 05 — Data Model (PostgreSQL)

## 1. Principles

- **PostgreSQL 16+** only (see ADR-001).
- Prefer **one database cluster**, multiple **schemas** (or DBs) per service ownership.
- UUID primary keys (`uuidv7` or `gen_random_uuid()`).
- All tenant-owned tables include `tenant_id UUID NOT NULL`.
- Soft deletes only where business requires; stock ledger is never deleted.
- Timestamps: `timestamptz`.
- Money is out of Release 1 scope; quantities use `numeric(18,6)` with UoM.

## 2. Schema layout

| Schema | Owner |
|--------|-------|
| `platform` | tenant-config |
| `catalog` | catalog |
| `inventory` | inventory |
| `workflow` | workflow |
| `qr` | qr |

Cross-schema FKs are allowed inside one Postgres instance for Release 1 co-location; when services use separate databases, replace FKs with IDs + validation APIs. Schema ownership remains per service regardless.

## 3. Table sketches

### platform

```sql
platform.tenants (
  id UUID PK,
  code CITEXT UNIQUE,
  name TEXT NOT NULL,
  status TEXT NOT NULL,
  default_locale TEXT NOT NULL DEFAULT 'en',
  default_timezone TEXT NOT NULL DEFAULT 'UTC',
  created_at TIMESTAMPTZ NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL
);

platform.tenant_branding (
  tenant_id UUID PK REFERENCES platform.tenants(id),
  product_name TEXT NOT NULL,
  company_name TEXT NOT NULL,
  logo_object_key TEXT,           -- 'tenants/<tenant>/logo-<hash>.png' in bucket wms-branding
  favicon_object_key TEXT,
  theme_json JSONB NOT NULL,      -- CSS variables / tokens
  qr_uri_scheme TEXT NOT NULL,    -- e.g. 'tenant://'; fixed at provisioning
  support_url TEXT,
  version INT NOT NULL DEFAULT 1, -- optimistic concurrency (ETag / If-Match)
  updated_by TEXT,
  updated_at TIMESTAMPTZ NOT NULL
);

platform.feature_flags (
  id UUID PK,
  tenant_id UUID NULL,            -- NULL = global default
  key TEXT NOT NULL,
  enabled BOOLEAN NOT NULL,
  UNIQUE (tenant_id, key)
);
```

### catalog

Every catalog table also carries `version INT` (optimistic concurrency, exposed as `ETag`), `created_at`, `updated_at`, `created_by`, `updated_by`. Codes are stored upper-case (CHECK) and unique per tenant; foreign keys are composite `(tenant_id, id)` so a row can never point into another tenant.

```sql
catalog.tenant_defaults (tenant_id UUID PK, seeded_at TIMESTAMPTZ);  -- lazy per-tenant seed marker

catalog.facilities (
  id UUID PK,
  tenant_id UUID NOT NULL,
  code TEXT NOT NULL,             -- immutable; ^[A-Z0-9][A-Z0-9_-]{0,31}$
  name TEXT NOT NULL,
  type TEXT NOT NULL,             -- site|warehouse|zone|rack|bin; child must be deeper than parent (levels may be skipped)
  parent_id UUID NULL,            -- FK (tenant_id, parent_id)
  path TEXT COLLATE "C" NOT NULL, -- dotted code chain, e.g. WH-01.A.R3; used for token facility scopes
  timezone TEXT NULL,             -- IANA name; NULL = tenant time zone
  status TEXT NOT NULL,           -- active|inactive; deactivate bottom-up, activate needs an active parent
  UNIQUE (tenant_id, code)
);  -- index (tenant_id, path text_pattern_ops) for "path = x OR path LIKE 'x.%'"

catalog.departments (id, tenant_id, code, name, status, UNIQUE (tenant_id, code));

catalog.store_kinds (
  id, tenant_id,
  code TEXT NOT NULL,             -- immutable; ^[a-z][a-z0-9_]{0,31}$ (storehouse, production_store, ...)
  name TEXT NOT NULL,
  default_allocatable BOOL NOT NULL,
  status TEXT NOT NULL,
  UNIQUE (tenant_id, code)
);

catalog.stores (
  id, tenant_id, code, name,
  kind_code TEXT NOT NULL,        -- FK (tenant_id, kind_code) -> store_kinds
  department_id UUID NULL,        -- FK (tenant_id, department_id)
  allocatable BOOL NOT NULL,
  is_default BOOL NOT NULL,       -- CHECK: the default is active and allocatable
  status TEXT NOT NULL,
  UNIQUE (tenant_id, code)
);  -- partial unique index: one is_default per tenant

catalog.uoms (
  id, tenant_id,
  code TEXT NOT NULL,             -- immutable
  name TEXT NOT NULL,
  decimal_places SMALLINT NOT NULL, -- 0..6, immutable
  status TEXT NOT NULL,
  UNIQUE (tenant_id, code)
);

catalog.skus (
  id UUID PK,
  tenant_id UUID NOT NULL,
  sku_code TEXT NOT NULL,         -- immutable
  name TEXT NOT NULL,
  description TEXT,
  category TEXT,
  tracking_mode TEXT NOT NULL,    -- lot_quantity|serialized_item|expiry_group; immutable
  serialize_on TEXT NULL,         -- receive|demand; serialized_item only (default receive)
  base_uom_id UUID NOT NULL,      -- FK (tenant_id, base_uom_id); immutable
  default_block_size INT NULL,    -- 2..100000; not for lot_quantity
  shelf_life_days INT NULL,       -- 1..36500
  requires_qc BOOL NOT NULL,      -- default true
  re_qc_on_transfer BOOL NOT NULL,-- default false
  status TEXT NOT NULL,
  UNIQUE (tenant_id, sku_code)
);

-- occupancy per place, fed by inventory.position_changed (the latest as_of wins); deactivation checks it
catalog.stock_positions (tenant_id, facility_id, store_id, stock_items INT, in_transit INT, as_of TIMESTAMPTZ,
  PK (tenant_id, facility_id, store_id));
```

**Per-tenant defaults.** On a tenant's first catalog request the service seeds 5 store kinds (storehouse, production_store, production_floor, stockyard, archive), 10 UoMs (EA, BOX, PACK, SET, ROLL, KG, G, L, ML, M) and the default store `MAIN`. Each seeded row emits its normal `catalog.*_created` event. `tenant_defaults` (`INSERT … ON CONFLICT DO NOTHING`) makes this race-safe. Names are stored in English; the web app shows them translated while a record keeps its seeded name, and as typed once renamed.

### inventory

As built in P2-D01–D07 (migration `0002_stock`). Every table has the primary key `(tenant_id, id)` and its foreign keys include `tenant_id`. Quantities are `NUMERIC(18,6)`.

**Local copy of catalog master data.** Inventory cannot read the `catalog` schema. It keeps the fields it needs in its own tables, filled from `wms.catalog.events` (consumer group `wms.inventory.catalog-events`, inbox table `inventory.inbox`). An event is applied only when its `version` is not older than the stored one, so replays and out-of-order delivery are harmless, and a resend of the same version (Administration > Maintenance > Resend catalog) repairs a copy that drifted. The topic is compacted, so a new or reset consumer can rebuild the whole copy.

```sql
inventory.uoms       (tenant_id, id, code, decimal_places, status, version)        -- UNIQUE (tenant_id, code)
inventory.skus       (tenant_id, id, sku_code, name, tracking_mode, serialize_on, base_uom_code,
                      shelf_life_days, default_block_size, requires_qc, re_qc_on_transfer, status, version)
inventory.facilities (tenant_id, id, code, name, type, path COLLATE "C", status, version)
inventory.stores     (tenant_id, id, code, name, kind_code, allocatable, is_default, status, version)
```

**Stock identity.** A *stock item* is what allocation picks and what carries expiry. A *pack* is only a container: its quantity and expiry are derived from its items.

```sql
inventory.packs (
  tenant_id, id, sku_id,
  code TEXT NOT NULL,                  -- base code B (PK-000123); units are B-U1..B-UN, groups B-G1..
  received_quantity NUMERIC(18,6) NOT NULL CHECK (received_quantity > 0),
  transaction_id UUID NOT NULL, received_at TIMESTAMPTZ NOT NULL,
  UNIQUE (tenant_id, code)
);

inventory.stock_items (
  tenant_id, id, sku_id,
  kind TEXT NOT NULL,                  -- lot | expiry_group | serial_item
  code TEXT NOT NULL,                  -- lot code, B-G<n> or B-<n>
  pack_id UUID NULL,                   -- NULL exactly for lots
  unit_index INT NULL,                 -- set exactly for serial units (1..N)
  expiry_date DATE NULL,               -- a day, not an instant; NULL = does not expire
  received_at TIMESTAMPTZ NOT NULL, transaction_id UUID NOT NULL
);
-- unique: lots (tenant_id, sku_id, code); other kinds (tenant_id, code); units (tenant_id, pack_id, unit_index)
```

| SKU `tracking_mode` | Stock items created by a receipt |
|---|---|
| `lot_quantity` | One lot per lot code; receiving the same code again tops it up (same expiry required) |
| `expiry_group` | One pack with one expiry group per expiry (`groups`), or several packs of `block_size` |
| `serialized_item`, `serialize_on = receive` | Packs of `block_size` units, one serial item per unit |
| `serialized_item`, `serialize_on = demand` | Packs holding one group; a later `serialize` transaction turns units into serial items |

**Quantities.** A *holding* is the quantity of one stock item at one position (facility, store) in one QC state. Balances are a view over holdings, so they cannot drift.

```sql
inventory.holdings (
  tenant_id, id, stock_item_id, sku_id, facility_id, store_id,
  qc_status TEXT NOT NULL,             -- pending | passed | failed
  quantity NUMERIC(18,6) NOT NULL CHECK (quantity >= 0),
  reserved NUMERIC(18,6) NOT NULL DEFAULT 0,
  UNIQUE (tenant_id, stock_item_id, facility_id, store_id, qc_status),
  CHECK (reserved >= 0 AND reserved <= quantity AND (qc_status = 'passed' OR reserved = 0))
);

VIEW inventory.balances  -- per (tenant, sku, facility, store) with stock on hand
  on_hand, pending_qc, qc_failed, reserved,
  expired,    -- passed stock whose expiry_date is before today
  available   -- passed, not expired, in an active allocatable store, minus reserved
```

**Transactions, ledger and reservations.**

```sql
inventory.transactions (
  tenant_id, id,
  idempotency_key TEXT NOT NULL,       -- UNIQUE (tenant_id, idempotency_key)
  kind TEXT NOT NULL,                  -- receipt | qc | consumption | adjustment | serialize | reserve | release
  document_type TEXT NULL, document_id UUID NULL, reason TEXT NULL,
  request_hash TEXT NOT NULL,          -- sha256 of the request; a reused key with another body is refused
  result JSONB NULL,                   -- the response, returned again on a replay
  actor TEXT NOT NULL, occurred_at TIMESTAMPTZ NOT NULL
);

inventory.ledger_entries (             -- append-only (trigger); corrections are new entries
  tenant_id, id, transaction_id, occurred_at,
  sku_id, stock_item_id, facility_id, store_id, qc_status,
  direction TEXT NOT NULL,             -- in | out
  quantity NUMERIC(18,6) NOT NULL CHECK (quantity > 0),
  kind TEXT NOT NULL,                  -- receipt | qc_pass | qc_fail | consumption | adjustment | serialize
  document_type TEXT NULL, document_id UUID NULL, actor TEXT NOT NULL
);

inventory.reservations (
  tenant_id, id, holding_id, stock_item_id, sku_id, facility_id, store_id,
  quantity NUMERIC(18,6) NOT NULL, open_quantity NUMERIC(18,6) NOT NULL,
  status TEXT NOT NULL,                -- active | released | consumed; active exactly while open_quantity > 0
  document_type TEXT NOT NULL, document_id UUID NOT NULL, transaction_id UUID NOT NULL,
  created_at TIMESTAMPTZ NOT NULL, closed_at TIMESTAMPTZ NULL
);

-- migration 0003: stock between two positions (transfer_out ships it, transfer_in receives it)
inventory.transit (
  tenant_id, id, stock_item_id, sku_id, qc_status /* as shipped */, quantity NUMERIC(18,6),
  from_facility_id, from_store_id, to_facility_id, to_store_id,   -- CHECK: the position changes
  status TEXT NOT NULL,                -- in_transit | received
  document_type, document_id, shipped_transaction_id, received_transaction_id,
  -- CHECK ((status = 'received') = (received_transaction_id IS NOT NULL))
  shipped_at, received_at
);

inventory.code_counters (tenant_id, name, value)   -- tenant-wide pack and lot code sequences
inventory.numbering (tenant_id PK, formats JSONB /* pack, group, unit, lot */, version, updated_by, updated_at)
```

**Code naming convention (per tenant, admin-editable at Operations settings → Code numbering).** Every code is a
prefix that says what it is plus a running number. Stock codes: pack `PK-000123`, its expiry groups
`PK-000123-G1`, its serialised units `PK-000123-U1`, generated batches `LT-YYYYMMDD-NNN`; documents are listed
under workflow below. No row in `inventory.numbering` means these defaults. A change applies to codes created
afterwards; existing codes keep their names, so code never parses a code to find its pack (`stock_items.pack_id`
and `unit_index` say it). Pack and batch prefixes must differ, as must group and unit markers.

**Defaults chosen by the owner (changeable).** Pack codes are tenant-wide. When a receipt gives no lot code, one is generated as above. When it gives no expiry, the expiry is the receipt date plus the SKU's `shelf_life_days`. Expired stock stays on hand but is never allocatable, reservable or consumable.

### workflow

Migration `0002_documents`. Every document table shares: `tenant_id, id, number (UNIQUE per tenant), status,
pending_key, last_error JSONB, attempts, version, created_by, updated_by, created_at, updated_at`.
`pending_key` is the idempotency key of the posting request the document is waiting for; inventory's answer
is applied only when it carries that key.

```sql
-- local copy of catalog master data, fed by wms.catalog.events (same or newer version wins)
workflow.uoms / skus / facilities (path COLLATE "C") / stores
workflow.code_counters (tenant_id, name, value);          -- document numbers RC-/QC-/IS-/PR-/TR-000001
workflow.numbering (tenant_id PK, prefixes JSONB, version, updated_by, updated_at);
  -- receipt RC, inspection QC, stock issue IS, production PR (also the default output batch code), transfer TR;
  -- all five must differ; a change applies to new numbers only
workflow.inbox (...);                                     -- consumed event ids
workflow.people (tenant_id, user_id, name, updated_at);   -- name from the token of everyone who writes a document

workflow.receipts (... status draft|posting|posted|cancelled, facility_id, store_id, source_ref, notes,
  transaction_id, result JSONB /* packs and items created */, posted_at);
workflow.receipt_lines (tenant_id, receipt_id, line_no, sku_id, quantity, lot_code, expiry_date,
  block_size, groups JSONB, unit_expiry JSONB);
workflow.inspections (... status open|posting|completed|cancelled, facility_id,
  source_type inbound_receipt|transfer, source_id, source_number, completed_at, completed_by);
workflow.inspection_lines (tenant_id, inspection_id, line_no, stock_item_id, code, sku_id, facility_id,
  store_id, quantity, passed_quantity, failed_quantity, reason_code, notes);  -- passed + failed = quantity
workflow.issues (... status draft|submitted|reserving|approved|fulfilling|fulfilled|releasing|cancelled,
  facility_id, store_id, strategy fefo|fifo, cost_center, needed_by, notes, approved_by, approved_at,
  fulfilled_at);
workflow.issue_lines (tenant_id, issue_id, line_no, sku_id UNIQUE per issue, quantity, fulfilled_quantity);
workflow.issue_reservations (tenant_id, id /* inventory's reservation id */, issue_id, stock_item_id, code,
  sku_id, facility_id, store_id, quantity, open_quantity, status, expiry_date);
workflow.transfer_routes (tenant_id, id, code, name, src_store_kind, src_store_id, src_facility_id,
  dst_store_kind, dst_store_id, dst_facility_id,       -- NULL = any; a facility selects its whole subtree
  requires_approval_role supervisor|tenant_admin, re_qc, allow_reverse, enabled, version, ...);
workflow.transfers (... status draft|approved|shipping|in_transit|receiving|received|cancelled,
  kind relocation|custody|relocation_custody, route_id, from_facility_id, from_store_id, to_facility_id,
  to_store_id, reason, re_qc, requires_approval_role /* copied from the route */, approved_by, approved_at,
  shipped_at, received_at);   -- CHECK (from_facility_id <> to_facility_id OR from_store_id <> to_store_id)
workflow.transfer_lines (tenant_id, transfer_id, line_no, sku_id, stock_item_id, qc_status, quantity);
workflow.transfer_transit (tenant_id, id /* inventory's transit id */, transfer_id, stock_item_id, code,
  sku_id, qc_status, quantity, status, expiry_date);
-- later: cycle_count_sessions, cycle_count_lines
```

### qr

```sql
qr.identities (
  id UUID PK,
  tenant_id UUID NOT NULL,
  value TEXT NOT NULL,
  kind TEXT NOT NULL,
  target_type TEXT NOT NULL,
  target_id UUID NOT NULL,
  active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL,
  UNIQUE (tenant_id, value)
);
```

## 4. Indexing (minimum)

- `(tenant_id)` on all hot tables (leading column in composites).
- `ledger_entries (tenant_id, sku_id, occurred_at DESC)`
- `ledger_entries (tenant_id, document_type, document_id)`
- `ledger_entries (tenant_id, stock_item_id)` and `(tenant_id, transaction_id)`
- `holdings (tenant_id, sku_id, facility_id, store_id)` for balances and allocation (FEFO/FIFO order on `stock_items.expiry_date`, `received_at`)
- `stock_items (tenant_id, pack_id)` for pack contents
- `facilities (tenant_id, path text_pattern_ops)` for facility subtree and scope filters
- `reservations (tenant_id, document_type, document_id)`
- `identities (tenant_id, value)` unique

## 5. Concurrency

- A posting takes a transaction-scoped advisory lock per (tenant, SKU) it touches, in sorted order (no deadlocks between postings), then reads holdings `FOR UPDATE`.
- The transaction row (with its unique idempotency key) is inserted first; a failed posting rolls everything back, a retry with the same key and body returns the stored result.
- Workflow and inventory are separate services: inventory exposes a single command API (`POST /transactions`); allocation can be previewed and then reserved in one `reserve` transaction.

## 6. Migration tooling

- **Alembic** per Python service (or monorepo alembic with schema prefixes).
- Migrations run as init/job containers before app traffic.
- Seed: non-prod tenant + facilities + SKUs via explicit seed profile only.

## 7. Row-level security (optional hardening)

Postgres RLS on `tenant_id = current_setting('app.tenant_id')` is a **Release 2 hardening option** after app-level enforcement and isolation tests are proven. Release 1 requires strict service middleware + automated isolation tests either way.

## Related

- [Domain Model](04-domain-model.md)
- [ADR-001](../adr/001-postgres-as-system-of-record.md)
- [ADR-004](../adr/004-ledger-first-inventory.md)
