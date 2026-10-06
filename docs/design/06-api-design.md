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
| GET | `/api/inventory/v1/balances` | Filter by facility/sku |
| GET | `/api/inventory/v1/lots` | Lot list / search |
| GET | `/api/inventory/v1/serials` | Serial list / search |
| GET | `/api/inventory/v1/ledger` | Movement history |
| POST | `/api/inventory/v1/allocations/preview` | FEFO/FIFO preview (no write) |
| POST | `/api/inventory/v1/transactions` | Internal command API for posting ledger batches |
| GET | `/api/inventory/v1/dashboard` | Aggregates for overview |

### Allocation preview request

```json
{
  "sku_id": "...",
  "facility_scope_id": "...",
  "quantity": "120",
  "strategy": "fefo"
}
```

### Allocation preview response

```json
{
  "strategy": "fefo",
  "requested": "120",
  "allocatable": "120",
  "picks": [
    { "kind": "lot", "lot_id": "...", "lot_code": "L-01", "expiry_at": "2026-11-01T00:00:00Z", "quantity": "80" },
    { "kind": "expiry_group", "expiry_group_id": "...", "group_code": "PK-0091-G1", "pack_id": "...", "expiry_at": "2026-12-15T00:00:00Z", "quantity": "30" },
    { "kind": "serial_item", "serial_item_id": "...", "serial_number": "ITEM-10042-7", "expiry_at": "2027-01-10T00:00:00Z", "quantity": "1" }
  ]
}
```

Each pick is a lot, an expiry group, or a serial unit (by SKU `tracking_mode`); the pack itself is never a pick. Response also lists `pack_id` for operator guidance.

### Packs and supplier QR (inventory)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/inventory/v1/packs` | List/search packs (`expiry_summary`: `uniform|mixed|none`) |
| GET | `/api/inventory/v1/packs/{id}` | Pack with its units / expiry groups |
| GET | `/api/inventory/v1/expiry-groups` | Groups by SKU/facility/expiry (near-expiry views) |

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
| `workflow.transfer_ship_requested` | User/scan shipped a transfer (inventory posts transfer_out) |
| `inventory.transfer_shipped` | Inventory posted the out leg; transfer is in transit |
| `inventory.transfer_rejected` | Inventory refused (e.g. insufficient available stock) |
| `workflow.transfer_receive_requested` | Destination confirmed receipt (inventory posts transfer_in) |
| `inventory.transfer_received` | Inventory posted the in leg; transfer complete |
| `inventory.adjusted` | Cycle count adjustment |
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
