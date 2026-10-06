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
```

**Per-tenant defaults.** On a tenant's first catalog request the service seeds 5 store kinds (storehouse, production_store, production_floor, stockyard, archive), 10 UoMs (EA, BOX, PACK, SET, ROLL, KG, G, L, ML, M) and the default store `MAIN`. Each seeded row emits its normal `catalog.*_created` event. `tenant_defaults` (`INSERT … ON CONFLICT DO NOTHING`) makes this race-safe. Names are stored in English; the web app shows them translated while a record keeps its seeded name, and as typed once renamed.

### inventory

```sql
inventory.lots (
  ...
  qty_on_hand NUMERIC(18,6) NOT NULL,
  qty_pending_qc NUMERIC(18,6) NOT NULL DEFAULT 0,
  qty_qc_failed NUMERIC(18,6) NOT NULL DEFAULT 0,
  qty_reserved NUMERIC(18,6) NOT NULL DEFAULT 0,
  ...
);

inventory.packs (  -- block of N units
  id UUID PK,
  tenant_id UUID NOT NULL,
  sku_id UUID NOT NULL,
  facility_id UUID NOT NULL,
  base_item_code CITEXT NOT NULL,
  block_size INT NOT NULL,
  qr_identity_id UUID NULL,
  qc_status TEXT NOT NULL,          -- pending|passed|failed
  status TEXT NOT NULL,
  -- NO expiry_at and NO authoritative qty here: a pack is a container.
  -- Expiry and remaining qty live on serial_items / expiry_groups.
  ...
);

inventory.expiry_groups (  -- sub-lot of a pack for bulk SKUs; mixed expiry in one pack
  id UUID PK,
  tenant_id UUID NOT NULL,
  pack_id UUID NOT NULL,
  sku_id UUID NOT NULL,
  facility_id UUID NOT NULL,
  group_code CITEXT NOT NULL,       -- e.g. base_item_code || '-G' || n
  qty_total NUMERIC(18,6) NOT NULL,
  qty_remaining NUMERIC(18,6) NOT NULL,
  expiry_at TIMESTAMPTZ NULL,
  qc_status TEXT NOT NULL,
  qr_identity_id UUID NULL,
  received_at TIMESTAMPTZ NOT NULL,
  UNIQUE (tenant_id, group_code)
);

inventory.serial_items (
  ...
  base_item_code CITEXT NOT NULL,
  unit_index INT NULL,              -- 1..N when from set
  serial_number CITEXT NOT NULL,    -- often base_item_code || '-' || unit_index
  pack_id UUID NULL,
  expiry_at TIMESTAMPTZ NULL,       -- per unit; may differ within the same pack
  qr_identity_id UUID NULL,
  qc_status TEXT NOT NULL,
  status TEXT NOT NULL,
  ...
  UNIQUE (tenant_id, serial_number)
);

inventory.balances (
  ...
  qty_on_hand NUMERIC(18,6) NOT NULL,
  qty_pending_qc NUMERIC(18,6) NOT NULL DEFAULT 0,
  qty_qc_failed NUMERIC(18,6) NOT NULL DEFAULT 0,
  qty_reserved NUMERIC(18,6) NOT NULL,
  qty_in_transit NUMERIC(18,6) NOT NULL DEFAULT 0,
  qty_quarantined NUMERIC(18,6) NOT NULL DEFAULT 0,
  -- available is derived or stored as QC-cleared on-hand - reserved
  ...
);

inventory.reservations (
  id UUID PK,
  tenant_id UUID NOT NULL,
  sku_id UUID NOT NULL,
  facility_id UUID NOT NULL,
  lot_id UUID NULL,
  serial_item_id UUID NULL,
  pack_id UUID NULL,
  expiry_group_id UUID NULL,
  quantity NUMERIC(18,6) NOT NULL,
  document_type TEXT NOT NULL,
  document_id UUID NOT NULL,
  status TEXT NOT NULL,
  expires_at TIMESTAMPTZ NULL,
  created_at TIMESTAMPTZ NOT NULL
);

inventory.ledger_entries (
  id UUID PK,
  tenant_id UUID NOT NULL,
  occurred_at TIMESTAMPTZ NOT NULL,
  sku_id UUID NOT NULL,
  facility_id UUID NOT NULL,
  store_id UUID NOT NULL,          -- custody unit holding the stock (default store if the tenant has one owner)
  lot_id UUID NULL,
  serial_item_id UUID NULL,
  pack_id UUID NULL,
  expiry_group_id UUID NULL,
  direction TEXT NOT NULL,         -- in|out
  quantity NUMERIC(18,6) NOT NULL CHECK (quantity > 0),
  kind TEXT NOT NULL,              -- includes qc_pass|qc_fail|receipt|consumption|...
  document_type TEXT NOT NULL,
  document_id UUID NOT NULL,
  actor_user_id TEXT NOT NULL,     -- Keycloak sub
  idempotency_key TEXT NOT NULL,
  correlation_id UUID NULL,
  metadata JSONB NOT NULL DEFAULT '{}',
  UNIQUE (tenant_id, idempotency_key)
);
```

Note: `available` is derived as QC-cleared on-hand minus reserved (pending_qc / qc_failed excluded).

### workflow

```sql
workflow.inbound_receipts (... status, facility_id, source_ref, ...);
workflow.inbound_receipt_lines (... sku_id, qty, lot_code, expiry_at, ...);
workflow.stock_issues (... status, strategy, cost_object, ...);
workflow.stock_issue_lines (... requested_qty, fulfilled_qty, ...);
workflow.stock_issue_allocations (... lot_id/serial_id, qty, ...);
workflow.transfer_orders (... from_facility_id, to_facility_id, from_store_id, to_store_id,
  route_id, kind, reason, status, ...);   -- CHECK (from_facility_id <> to_facility_id OR from_store_id <> to_store_id)
workflow.transfer_lines (...);
workflow.transfer_routes (id, tenant_id, code, name, src_selector JSONB, dst_selector JSONB,
  requires_approval_role, re_qc BOOL, allow_reverse BOOL, enabled BOOL);
workflow.cycle_count_sessions (...);
workflow.cycle_count_lines (...);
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
- `lots (tenant_id, facility_id, sku_id, expiry_at)` for FEFO
- `lots (tenant_id, facility_id, sku_id, received_at)` for FIFO
- `serial_items (tenant_id, facility_id, sku_id, expiry_at) WHERE status='available' AND qc_status='passed'` for FEFO on serialized units
- `expiry_groups (tenant_id, facility_id, sku_id, expiry_at) WHERE qty_remaining > 0 AND qc_status='passed'` for FEFO on bulk groups
- `serial_items (tenant_id, status, facility_id)`
- `identities (tenant_id, value)` unique

## 5. Concurrency

- Balance updates use `SELECT … FOR UPDATE` on `inventory.balances` / lot rows inside the posting transaction.
- Idempotency unique constraint makes retries safe.
- Serializable or careful repeatable-read for allocation + post in one TX when co-located; if workflow and inventory are separate services, inventory exposes a single `post_transaction` command API.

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
