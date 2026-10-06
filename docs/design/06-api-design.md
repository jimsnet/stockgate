# 06 — API Design

## 1. Conventions

| Item | Choice |
|------|--------|
| Style | REST + JSON, OpenAPI 3.1 |
| Gateway prefix | `/api/{domain}/v1/...` |
| Auth | `Authorization: Bearer <JWT>` |
| Tenant | Claim `tenant_id` in token **or** `X-Tenant-Id` validated against token membership |
| Idempotency | Header `Idempotency-Key` on POST/PATCH that mutates stock |
| Errors | RFC 7807 problem+json |
| Pagination | `cursor` or `limit`/`offset` with `total` where cheap |
| Time | ISO-8601 UTC |
| I18n messages | Error `code` stable; client translates |

### Error shape

```json
{
  "type": "https://docs.local/errors/insufficient-stock",
  "title": "Insufficient stock",
  "status": 409,
  "code": "INSUFFICIENT_STOCK",
  "detail": "Requested 100, allocatable 40",
  "instance": "/api/inventory/v1/allocations",
  "extras": { "requested": "100", "allocatable": "40" }
}
```

## 2. Platform APIs (`svc-platform`)

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| GET | `/api/platform/v1/bootstrap` | Public* | Product name, logo URL, theme tokens, locales |
| GET | `/api/platform/v1/tenants/me` | User | Current tenant profile |
| GET/PATCH | `/api/platform/v1/branding` | Admin | Read/change names, support URL, theme, default language and time zone |
| PUT/DELETE | `/api/platform/v1/branding/assets/{logo\|favicon}` | Admin | Upload (raw image body) or remove the logo/favicon |
| GET | `/api/platform/v1/assets/{logo\|favicon}-<hash>.png` | Public* | The current logo/favicon of the host's tenant |
| GET/PUT | `/api/platform/v1/feature-flags` | Admin | Flags |

\*Public. Tenant resolution order: `?tenant=<code>`, else the first `X-Forwarded-Host`/`Host` value (lower-cased, port stripped) looked up in `platform.tenant_hosts`, else the only active tenant on a single-tenant install. With several tenants and an unmapped host the answer is `404 TENANT_NOT_FOUND` (it never guesses). Suspended tenants are not served.

**Bootstrap response** (`Cache-Control: public, max-age=60`, weak `ETag`, `304` on `If-None-Match`, `Vary: Host, X-Forwarded-Host`):

```json
{
  "tenant_code": "default",
  "default_locale": "en",
  "default_timezone": "Asia/Kolkata",
  "locales": [{ "code": "ar", "native_name": "العربية", "dir": "rtl" }],
  "branding": {
    "product_name": "…", "company_name": "…",
    "logo_url": null, "favicon_url": null, "support_url": null,
    "theme": { "color": { "…": "…" }, "radius": {}, "typography": {}, "mode": "light" }
  },
  "version": "2026-10-06T00:00:00+00:00"
}
```

Not public: `qr_uri_scheme`, internal object keys. `logo_url`/`favicon_url` are `null` until an image is uploaded.

**Branding administration** (roles `tenant_admin` or `platform_admin`, always the caller's tenant). Every response is the full record (`BrandingResponse`, includes `qr_uri_scheme` and `version`) with `ETag: "<version>"`; writes accept an optional `If-Match` (`412 VERSION_MISMATCH` when stale), bump `version`, record `updated_by` and emit `platform.branding_updated` (`{tenant_code, version, changed[]}`) in the same transaction.

- `PATCH /branding` (unknown fields `422`): `product_name`, `company_name` (1–200 chars), `support_url` (`http`/`https`, `null` clears), `theme` (**replaces** the whole theme; validated as below), `default_locale` (`en`/`hi`/`ar`), `default_timezone` (IANA name). `qr_uri_scheme` is fixed at provisioning (printed labels carry it). An empty body changes nothing.
- `PUT /branding/assets/{kind}`: the request body is the image file itself with an `image/*` content type (no multipart). Logo: PNG, JPEG or WebP; favicon: PNG, ICO or WebP. Max 2 MiB, source sides 16–4096 px. The image is decoded and **re-encoded as PNG** (drops metadata and anything appended to the file), fitted to 1024×256 (logo) or 256×256 and padded square (favicon), never upscaled. SVG is refused (it can carry script; labels need raster). Uploading the same pixels again is a no-op. The replaced object is deleted after the commit.
- `DELETE /branding/assets/{kind}`: removes the image (no-op when there is none).

| Code | Status | When |
|------|--------|------|
| `IMAGE_TOO_LARGE` | 413 | Body over 2 MiB |
| `UNSUPPORTED_IMAGE_TYPE` | 415 | Not `image/*`, not decodable, or a format not accepted for this kind (`extras.accepted`) |
| `INVALID_IMAGE` | 422 | Empty or corrupt file |
| `IMAGE_DIMENSIONS` | 422 | A side below 16 or above 4096 px |
| `OBJECT_STORE_UNAVAILABLE` | 503 | Object storage not configured or not reachable (the rest of branding still works) |

**Assets** are content-addressed: stored at `tenants/<tenant>/<kind>-<hash>.png` in the `wms-branding` bucket and served at `/api/platform/v1/assets/<kind>-<hash>.png` with `Cache-Control: public, max-age=31536000, immutable`, `Content-Security-Policy: default-src 'none'; sandbox` and `Vary: Host, X-Forwarded-Host`. The tenant is resolved like bootstrap; any name other than that tenant's current file is `404 ASSET_NOT_FOUND`, so a new upload means a new URL and old URLs stop working.

**Theme values are validated** (colors as hex/rgb[a]/hsl[a], lengths as px/rem/em, font lists without `;{}()` and with balanced quotes, no unknown keys). Clients must apply tokens with `style.setProperty`, never by concatenating CSS text. A stored theme that fails validation is replaced by the default theme and logged as an error.

## 3. Catalog APIs

| Method | Path | Purpose |
|--------|------|---------|
| GET/POST | `/api/catalog/v1/facilities` | List (`q`, `status`, `type`, `parent_id`) / create |
| GET/PATCH | `/api/catalog/v1/facilities/{id}` | Detail / rename, move (`parent_id`), retype, `timezone`, `status` |
| GET | `/api/catalog/v1/facilities/tree` | Nested tree (`status`); nodes whose parent is outside the caller's scope become roots |
| GET/POST | `/api/catalog/v1/stores` | List (`q`, `status`, `kind_code`, `department_id`, `allocatable`; default store first) / create |
| GET/PATCH | `/api/catalog/v1/stores/{id}` | Detail / update; `is_default: true` moves the default here |
| GET/POST | `/api/catalog/v1/store-kinds` | Store kind vocabulary |
| PATCH | `/api/catalog/v1/store-kinds/{id}` | Rename, `default_allocatable`, `status` |
| GET/POST | `/api/catalog/v1/departments` | Departments |
| GET/PATCH | `/api/catalog/v1/departments/{id}` | Detail / update |
| GET/POST | `/api/catalog/v1/uoms` | Units of measure |
| GET/PATCH | `/api/catalog/v1/uoms/{id}` | Detail / rename, `status` |
| GET/POST | `/api/catalog/v1/skus` | List (`q`, `status`, `tracking_mode`, `category`) / create |
| GET/PATCH | `/api/catalog/v1/skus/{id}` | Detail / update policies |
| GET | `/api/catalog/v1/skus/categories` | Distinct categories in use (for pickers) |

**Lists** return `{ items, total, limit, offset }` (`limit` 1..200, default 50). `q` matches code or name (case-insensitive, `%`/`_` taken literally).

**Roles.** Reads: every tenant role incl. `service_worker`. Writes to facilities, stores, kinds, departments and UoMs: `tenant_admin`, `platform_admin`. SKU writes: those plus `supervisor`. Facility reads are limited to the caller's facility scopes (`*` sees everything); creating or moving a facility to the top level needs `*`.

**Concurrency.** Every record has `version`; responses carry `ETag: "<version>"`. A PATCH may send `If-Match: "<version>"` → `412 VERSION_MISMATCH` when stale, `400 INVALID_IF_MATCH` when malformed. Without `If-Match` the last write wins. A PATCH that changes nothing does not bump the version or emit an event.

**PATCH bodies** reject unknown and immutable fields with `422` (facility/UoM/kind `code`, SKU `sku_code`, `tracking_mode`, `base_uom_id`, UoM `decimal_places`). `null` is only accepted for nullable fields (`NULL_NOT_ALLOWED` otherwise).

**Error codes** (`extras` in brackets):

| Code | Status | When |
|------|--------|------|
| `FACILITY_CODE_TAKEN`, `STORE_CODE_TAKEN`, `STORE_KIND_CODE_TAKEN`, `DEPARTMENT_CODE_TAKEN`, `UOM_CODE_TAKEN`, `SKU_CODE_TAKEN` | 409 | Duplicate code in the tenant |
| `PARENT_NOT_FOUND`, `PARENT_INACTIVE`, `INVALID_PARENT_TYPE`, `INVALID_FACILITY_TYPE`, `FACILITY_CYCLE` | 404/409/422 | Hierarchy rules |
| `FACILITY_HAS_ACTIVE_CHILDREN` | 409 | Deactivate children first |
| `FACILITY_OUT_OF_SCOPE` | 403 | Outside the caller's facility scopes |
| `INVALID_TIMEZONE` | 422 | Not an IANA zone |
| `STORE_KIND_NOT_FOUND`, `STORE_KIND_INACTIVE`, `STORE_KIND_IN_USE` | 404/409 | Store kind rules |
| `DEPARTMENT_NOT_FOUND`, `DEPARTMENT_INACTIVE`, `DEPARTMENT_IN_USE` | 404/409 | Department rules |
| `DEFAULT_STORE_REQUIRED` | 409 | The default store cannot be deactivated, made non-allocatable or un-defaulted directly |
| `STORE_NOT_ELIGIBLE_AS_DEFAULT` | 409 | Only an active, allocatable store can become the default |
| `UOM_NOT_FOUND`, `UOM_INACTIVE`, `UOM_IN_USE` | 404/409 | Unit rules |
| `SERIALIZE_ON_NOT_APPLICABLE`, `BLOCK_SIZE_NOT_APPLICABLE` | 422 | SKU policy does not fit its tracking mode |
| `REFERENCE_NOT_FOUND` | 409 | A referenced row disappeared concurrently |

## 4. Inventory APIs

| Method | Path | Purpose |
|--------|------|---------|
All reads are open to every tenant role and filtered to the caller's facility scope. `facility_id` filters mean "this facility and everything below it". Quantities are decimal strings; responses always carry 6 decimals (`"12.500000"`). Lists use the `{items, total, limit, offset}` page shape.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/inventory/v1/balances` | Per SKU and position: `on_hand`, `pending_qc`, `qc_failed`, `reserved`, `expired`, `available`. Filters `sku_id`, `facility_id`, `store_id` |
| GET | `/api/inventory/v1/stock` | Stock on hand by lot, expiry group or serial unit (with QC state, reserved, expiry, `expired`). Filters `sku_id`, `facility_id`, `store_id`, `pack_id`, `kind`, `qc_status`, `q` (code), `expires_before`; `order` = `expiry` \| `code` \| `received` |
| GET | `/api/inventory/v1/packs` | Packs with stock left: `quantity_remaining`, `expiry_summary` (`uniform` \| `mixed` \| `none`), `earliest_expiry`, `distinct_expiries`. Filters `sku_id`, `facility_id`, `q` |
| GET | `/api/inventory/v1/packs/{id}` | A pack with its contents (expiry groups or units) |
| GET | `/api/inventory/v1/ledger` | Movements, newest first. Filters `sku_id`, `facility_id`, `store_id`, `stock_item_id`, `transaction_id`, `document_id` |
| GET | `/api/inventory/v1/reservations` | Filters `document_type`, `document_id`, `sku_id`, `status` |
| POST | `/api/inventory/v1/allocations/preview` | FEFO/FIFO preview (no write) |
| POST | `/api/inventory/v1/transactions` | The one command API that changes stock |
| GET | `/api/inventory/v1/transactions/{id}` | The stored result of a transaction |

Not built yet: `/dashboard` (aggregates for the overview page).

### Transactions

`POST /transactions` takes one transaction of a given `kind` with 1–500 `lines` and posts it atomically: every line succeeds or nothing is stored. Common fields: `idempotency_key` (8–128 of `A-Za-z0-9._:-`, unique per tenant), optional `document_type` + `document_id` (together), optional `reason`.

| `kind` | Who may post | Line fields | Effect |
|---|---|---|---|
| `receipt` | `service_worker` | `sku_id`, `facility_id`, `store_id`? (default store), `quantity`, `lot_code`?, `expiry_date`?, `block_size`?, `groups`? `[{quantity, expiry_date}]`, `unit_expiry`? `[date]` | Creates lots, packs, groups or units (see the data model). Stock lands in `pending` when the SKU requires QC, otherwise `passed` |
| `qc` | `service_worker` | `stock_item_id` or `pack_id`, `facility_id`, `store_id`, `quantity`? (item only; default all pending), `decision` `pass` \| `fail`, `reason_code`? | Moves pending stock to `passed` or `failed` |
| `consumption` | `service_worker` | `stock_item_id`, `facility_id`, `store_id`, `quantity`, `reservation_id`? | Takes passed, unexpired stock from an allocatable store; with a reservation it uses the reserved part first |
| `adjustment` | admins, `supervisor`, `service_worker` | `stock_item_id`, `facility_id`, `store_id`, `qc_status`, `delta` (signed, not zero) | Corrects a quantity; `reason` is required |
| `serialize` | `service_worker` | `stock_item_id` (a serialize-on-demand group), `facility_id`, `store_id`, `qc_status` (default `passed`), `quantity` (units) | Splits units off the group as `{pack}-{n}`, numbering on from the highest index |
| `reserve` | `service_worker` | either a pick (`stock_item_id`, `facility_id`, `store_id`) or `sku_id` + `strategy`; `quantity` | Reserves available stock for the transaction's document (required) |
| `release` | `service_worker` | `reservation_id`, `quantity`? (default all open) | Gives reserved stock back |

Other roles get `403 ROLE_NOT_ALLOWED`: stock changes through documents, which the workflow service (P2-F) posts with its service account.

The response (`201`) lists `movements` (per stock item and position: `from_status` → `to_status`, quantity, ledger kind), created `packs` and `stock_items`, and touched `reservations`. Sending the same key with the same body again returns the stored response with `200` and header `Idempotent-Replayed: true`; the same key with a different body gives `409 IDEMPOTENCY_KEY_REUSED`.

```json
{
  "kind": "receipt",
  "idempotency_key": "rcpt-2026-10-06-0001",
  "document_type": "inbound_receipt",
  "document_id": "...",
  "lines": [
    { "sku_id": "...", "facility_id": "...", "quantity": "50",
      "groups": [ { "quantity": "30", "expiry_date": "2027-03-01" },
                  { "quantity": "15", "expiry_date": "2027-06-01" },
                  { "quantity": "5",  "expiry_date": "2027-09-01" } ] }
  ]
}
```

| Code | Status | Meaning |
|---|---|---|
| `SKU_NOT_FOUND`, `FACILITY_NOT_FOUND`, `STORE_NOT_FOUND` | 422 | Not (yet) in inventory's copy of the catalog |
| `STOCK_ITEM_NOT_FOUND`, `PACK_NOT_FOUND`, `RESERVATION_NOT_FOUND`, `TRANSACTION_NOT_FOUND` | 404 | Unknown id (or outside the caller's facility scope) |
| `QUANTITY_PRECISION` | 422 | More decimals than the SKU's unit allows, or a fraction of a serialized unit |
| `FIELD_NOT_APPLICABLE` | 422 | The field does not fit the SKU's tracking mode (for example `groups` on a lot SKU) |
| `GROUPS_TOTAL_MISMATCH`, `UNIT_EXPIRY_COUNT`, `TOO_MANY_UNITS` | 422 | Groups must add up to the quantity; one `unit_expiry` per unit; at most 10 000 units per line |
| `SKU_INACTIVE`, `FACILITY_INACTIVE`, `STORE_INACTIVE` | 409 | Cannot receive into inactive master data |
| `DEFAULT_STORE_UNKNOWN` | 409 | No `store_id` given and no default store is known yet |
| `LOT_EXPIRY_MISMATCH` | 409 | Topping up a lot with a different expiry |
| `NOTHING_PENDING_QC` | 409 | No pending stock to decide on |
| `INSUFFICIENT_STOCK` | 409 | Extras `available`, `requested`, `code` |
| `QC_PENDING`, `QC_FAILED` | 409 | The stock exists but is not released |
| `STOCK_EXPIRED`, `STORE_NOT_ALLOCATABLE` | 409 | Expired stock and stock in a non-allocatable store cannot be used |
| `RESERVATION_MISMATCH`, `RESERVATION_CLOSED` | 409 | The reservation does not cover this stock, or is no longer open |
| `SERIAL_QUANTITY` | 409 | A serial unit can only ever hold 1 |
| `NOT_SERIALIZABLE` | 409 | Only groups of serialize-on-demand SKUs can be serialized |
| `ROLE_NOT_ALLOWED` | 403 | The caller's role may not post this kind |
| `IDEMPOTENCY_KEY_REUSED` | 409 | See above |

### Allocation preview request

```json
{
  "sku_id": "...",
  "quantity": "120",
  "strategy": "fefo",
  "facility_id": "...",
  "store_id": "..."
}
```

`facility_id` (a subtree) and `store_id` are optional. FEFO orders by expiry date (no expiry last), then receipt time and code; FIFO by receipt time and code. Only passed, unreserved, unexpired stock in active allocatable stores within the caller's scope counts.

### Allocation preview response

```json
{
  "sku_id": "...",
  "strategy": "fefo",
  "requested": "120.000000",
  "allocatable": "110.000000",
  "shortage": "10.000000",
  "picks": [
    { "kind": "lot", "stock_item_id": "...", "code": "L-20261001-001", "pack_id": null, "pack_code": null,
      "facility_id": "...", "facility_code": "WH-01", "store_id": "...", "store_code": "MAIN",
      "expiry_date": "2026-11-01", "quantity": "80.000000" },
    { "kind": "expiry_group", "stock_item_id": "...", "code": "P-000091-G1", "pack_id": "...", "pack_code": "P-000091",
      "facility_id": "...", "facility_code": "WH-01", "store_id": "...", "store_code": "MAIN",
      "expiry_date": "2026-12-15", "quantity": "30.000000" }
  ]
}
```

Each pick is a lot, an expiry group or a serial unit; the pack itself is never a pick, but `pack_code` tells the operator which container to open. A pick can be passed unchanged to a `reserve` line.

Stores (custody units) are catalog APIs, see §3.

### Supplier QR profiles (platform/catalog)

| Method | Path | Purpose |
|--------|------|---------|
| GET/POST | `/api/catalog/v1/suppliers/{id}/qr-profile` | Parser config: `opaque` \| `url_template` \| `gs1` \| `regex` |
| POST | `/api/catalog/v1/suppliers/{id}/qr-profile/test` | Try a sample scan string, show parsed code/lot/expiry |

### Receipt line (pack / expiry groups)

```json
{
  "sku_id": "...",
  "supplier_id": "...",
  "supplier_qr": "raw scanned string",
  "pack_size": 50,
  "expiry_groups": [
    { "quantity": "30", "expiry_at": "2027-03-01" },
    { "quantity": "15", "expiry_at": "2027-06-01" },
    { "quantity": "5",  "expiry_at": "2027-09-01" }
  ],
  "idempotency_key": "..."
}
```

For `serialized_item` SKUs use `units: [{ "expiry_at": "..." }, …]` (or `default_expiry_at` + overrides). Sum of group quantities must equal `pack_size`. A `supplier_qr` already received returns `409` problem+json (`duplicate_supplier_code`); supervisors may retry with `override_reason`.

## 5. Workflow APIs

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/api/workflows/v1/receipts` | Create inbound draft |
| POST | `/api/workflows/v1/receipts/{id}/post` | Post receipt → inventory |
| POST | `/api/workflows/v1/issues` | Create stock issue |
| POST | `/api/workflows/v1/issues/{id}/allocate` | Attach preview picks |
| POST | `/api/workflows/v1/issues/{id}/submit` | Submit for approval |
| POST | `/api/workflows/v1/issues/{id}/approve` | Supervisor approve |
| POST | `/api/workflows/v1/issues/{id}/fulfill` | Post consumption |
| POST | `/api/workflows/v1/transfers` | Create transfer: `from {facility_id, store_id}` → `to {facility_id, store_id}`, lines, `reason`; must match an enabled transfer route; response includes derived `kind` |
| POST | `/api/workflows/v1/transfers/{id}/ship` | Ship: returns `202`, status `shipping`, then `in_transit` once inventory confirms |
| POST | `/api/workflows/v1/transfers/{id}/receive` | Receive: returns `202`, status `receiving`, then `received` |
| GET/POST/PATCH | `/api/workflows/v1/transfer-routes` | Tenant-configurable allowed routes (source/destination selectors, approval role, re-QC) |
| POST | `/api/workflows/v1/cycle-counts` | Start count |
| POST | `/api/workflows/v1/cycle-counts/{id}/complete` | Complete + variances |

## 6. QR APIs

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/api/qr/v1/identities` | Mint identity (item/block/sku/…) |
| POST | `/api/qr/v1/identities/explode` | Mint block + `{base}-1`…`{base}-N` item QRs |
| GET | `/api/qr/v1/identities/{value}` | Resolve |
| POST | `/api/qr/v1/resolve` | Resolve body `{ "value": "..." }` |
| POST | `/api/qr/v1/actions` | Scan action: `received` \| `transferred` \| `quality_checked` \| `consumed` |
| POST | `/api/qr/v1/labels/render` | PNG/PDF using tenant branding |

### Explode request (per-item suffixes)

```json
{
  "base_item_code": "ITEM-10042",
  "block_size": 3,
  "mint_block_qr": true,
  "sku_id": "..."
}
```

Creates identities `ITEM-10042-1`, `ITEM-10042-2`, `ITEM-10042-3` (+ optional block QR).

### Scan action request

```json
{
  "value": "ITEM-10042-2",
  "action": "quality_checked",
  "decision": "pass",
  "idempotency_key": "..."
}
```

## 6b. QC APIs (workflow)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/workflows/v1/qc/queue` | Pending QC work |
| POST | `/api/workflows/v1/qc/inspections` | Create inspection |
| POST | `/api/workflows/v1/qc/inspections/{id}/complete` | Pass/fail lines |

## 7. Auth-facing (Keycloak)

Not custom login APIs. Web uses OIDC Authorization Code + PKCE.

App may expose:

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/platform/v1/me` | Profile from JWT + local preferences |
| POST | `/api/notification/v1/test-email` | `tenant_admin`: queue a test e-mail (outbox, Kafka, consumer, SMTP); `202` with `event_id` |
| GET | `/api/notification/v1/deliveries` | `tenant_admin`: recent e-mail deliveries of the caller's tenant (`sent` / `failed`) |

## 8. Events (outbox)

| Event | When |
|-------|------|
| `inventory.stock_received` | Receipt posted / scan received |
| `inventory.qc_passed` | QC cleared stock to available |
| `inventory.qc_failed` | QC rejected stock |
| `inventory.stock_consumed` | Issue fulfilled / scan consumed |
| `inventory.units_serialized` | Units of a serialize-on-demand pack got their own codes |
| `inventory.stock_reserved` / `inventory.reservation_released` | Stock reserved for a document / given back |
| `workflow.transfer_ship_requested` | User/scan shipped a transfer (inventory posts transfer_out) |
| `inventory.transfer_shipped` | Inventory posted the out leg; transfer is in transit |
| `inventory.transfer_rejected` | Inventory refused (e.g. insufficient available stock) |
| `workflow.transfer_receive_requested` | Destination confirmed receipt (inventory posts transfer_in) |
| `inventory.transfer_received` | Inventory posted the in leg; transfer complete |
| `inventory.adjusted` | Stock correction (cycle count or supervisor) |
| `platform.branding_updated` | Branding change |
| `catalog.<aggregate>_created` / `catalog.<aggregate>_updated` | Facility, store, store_kind, department, uom or sku changed (topic `wms.catalog.events`). Payload is the full record plus `changed` (field names) on updates, so consumers can keep a local copy without calling back |

Outbox table per service; worker/relay publishes to **Apache Kafka** topics. Consumers (notification, projections, integrations) process idempotently. See [ADR-008](../adr/008-kafka-decoupling.md).

## 9. Versioning & compatibility

- URL version `v1`.
- Additive fields preferred; breaking changes → `v2`.
- OpenAPI published per service; gateway aggregates or docs portal later.

## 10. Legacy tRPC → product API map

| Legacy procedure | Product API |
|---------------------|---------|
| `inventory.dashboard` | `GET /api/inventory/v1/dashboard` |
| `inventory.locations` | `GET /api/catalog/v1/facilities` + balances |
| `inventory.products` | `GET /api/inventory/v1/lots` |
| `inventory.productHistory` | `GET /api/inventory/v1/ledger` |
| `inventory.consume` | preview + issue fulfill APIs |
| `inventory.requestTransfer` | transfer ship/receive APIs |
| `inventory.generateSkuQr` / `resolveQr` | `/api/qr/v1/*` |
| `auth.me` / logout | OIDC + `/me` |

## Related

- [Auth & Security](07-auth-and-security.md)
- [System Architecture](03-system-architecture.md)
