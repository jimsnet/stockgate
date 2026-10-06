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
| GET/PUT | `/api/platform/v1/branding` | Admin | Read/update branding |
| GET/PUT | `/api/platform/v1/feature-flags` | Admin | Flags |

\*Public. Tenant resolution order: `?tenant=<code>`, else the first `X-Forwarded-Host`/`Host` value (lower-cased, port stripped) looked up in `platform.tenant_hosts`, else the only active tenant on a single-tenant install. With several tenants and an unmapped host the answer is `404 TENANT_NOT_FOUND` (it never guesses). Suspended tenants are not served.

**Bootstrap response** (`Cache-Control: public, max-age=60`, weak `ETag`, `304` on `If-None-Match`, `Vary: Host, X-Forwarded-Host`):

```json
{
  "tenant_code": "default",
  "default_locale": "en",
  "locales": [{ "code": "ar", "native_name": "العربية", "dir": "rtl" }],
  "branding": {
    "product_name": "…", "company_name": "…",
    "logo_url": null, "favicon_url": null, "support_url": null,
    "theme": { "color": { "…": "…" }, "radius": {}, "typography": {}, "mode": "light" }
  },
  "version": "2026-10-06T00:00:00+00:00"
}
```

Not public: `qr_uri_scheme`, internal object keys. `logo_url`/`favicon_url` are `/api/platform/v1/assets/{logo|favicon}` and only present once an asset exists (upload and the asset route are P2-C03).

`GET /branding` (roles `tenant_admin` or `platform_admin`) returns the full record including `qr_uri_scheme`, scoped to the caller's tenant.

**Theme values are validated** (colors as hex/rgb[a]/hsl[a], lengths as px/rem/em, font lists without `;{}()` and with balanced quotes, no unknown keys). Clients must apply tokens with `style.setProperty`, never by concatenating CSS text. A stored theme that fails validation is replaced by the default theme and logged as an error.

## 3. Catalog APIs

| Method | Path | Purpose |
|--------|------|---------|
| GET/POST | `/api/catalog/v1/facilities` | List/create facilities |
| GET/PATCH | `/api/catalog/v1/facilities/{id}` | Detail/update |
| GET | `/api/catalog/v1/facilities/tree` | Hierarchy |
| GET/POST | `/api/catalog/v1/skus` | SKU master |
| GET/PATCH | `/api/catalog/v1/skus/{id}` | SKU detail |
| GET/POST | `/api/catalog/v1/uoms` | Units |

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

### Stores (catalog)

| Method | Path | Purpose |
|--------|------|---------|
| GET/POST | `/api/catalog/v1/stores` | List / create stores (custody units) |
| PATCH | `/api/catalog/v1/stores/{id}` | Rename, set `allocatable`, link a department, deactivate |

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
