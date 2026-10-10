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
| Sorting and column filters | Paged lists take `sort=key` (ascending) or `sort=-key` (descending) and repeated `filter=key:value` (see below) |
| Time | ISO-8601 UTC |
| I18n messages | Error `code` stable; client translates |

**Sorting and column filters.** Every paged list that the web app shows as a table accepts `sort` and `filter`
on the keys of its own columns (each endpoint keeps a fixed list, for example receipts: `number`, `status`,
`facility`, `supplier`, `ref`, `lines`, `created`). Filters combine with AND and with the endpoint's other
parameters, and apply before paging, so `total` counts the filtered rows. The value depends on the column:

| Column kind | Value | Matches |
|-------------|-------|---------|
| text | any text | contains, case-insensitive (`%`/`_` taken literally) |
| exact (status, kind, yes/no) | `posted`, `true` | equal |
| number | `12`, `>12`, `>=12`, `<12`, `<=12`, `=12` | the comparison |
| date | `2026-10-07` or `2026-10-01..2026-10-31` (either end may be empty) | that day or range, inclusive |

An unknown key or an unreadable value is `422 FILTER_INVALID` / `422 SORT_INVALID`. Values are always bound
parameters; keys map to whitelisted SQL expressions.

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
| GET/PATCH | `/api/platform/v1/branding` | Admin | Read/change names, support URL, default language and time zone |
| GET | `/api/platform/v1/themes` | User | Built-in and saved themes, and the organisation's default |
| POST / PUT / DELETE | `/api/platform/v1/themes`, `/themes/{id}` | Admin | Save, change (If-Match) or delete a saved theme |
| PUT | `/api/platform/v1/themes/default` | Admin | Make a theme the organisation's default |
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
    "theme": { "color": { "…": "…" }, "radius": {}, "typography": {}, "mode": "light" },
    "default_theme_id": "light"
  },
  "version": "2026-10-06T00:00:00+00:00"
}
```

Not public: `qr_uri_scheme`, internal object keys. `logo_url`/`favicon_url` are `null` until an image is uploaded.

**Branding administration** (roles `tenant_admin` or `platform_admin`, always the caller's tenant). Every response is the full record (`BrandingResponse`, includes `qr_uri_scheme` and `version`) with `ETag: "<version>"`; writes accept an optional `If-Match` (`412 VERSION_MISMATCH` when stale), bump `version`, record `updated_by` and emit `platform.branding_updated` (`{tenant_code, version, changed[]}`) in the same transaction.

- `PATCH /branding` (unknown fields `422`, including `theme`: themes are managed below): `product_name`, `company_name` (1–200 chars), `support_url` (`http`/`https`, `null` clears), `default_locale` (`en`/`hi`/`ar`), `default_timezone` (IANA name). `qr_uri_scheme` is fixed at provisioning (printed labels carry it). An empty body changes nothing.
- `PUT /branding/assets/{kind}`: the request body is the image file itself with an `image/*` content type (no multipart). Logo: PNG, JPEG or WebP; favicon: PNG, ICO or WebP. Max 2 MiB, source sides 16–4096 px. The image is decoded and **re-encoded as PNG** (drops metadata and anything appended to the file), fitted to 1024×256 (logo) or 256×256 and padded square (favicon), never upscaled. SVG is refused (it can carry script; labels need raster). Uploading the same pixels again is a no-op. The replaced object is deleted after the commit; an upload whose save fails deletes the object it stored. An hourly sweeper removes any object under `tenants/` that no branding row references and that is older than ten minutes (`ASSET_SWEEPER_*` settings).
- `DELETE /branding/assets/{kind}`: removes the image (no-op when there is none).

| Code | Status | When |
|------|--------|------|
| `IMAGE_TOO_LARGE` | 413 | Body over 2 MiB |
| `UNSUPPORTED_IMAGE_TYPE` | 415 | Not `image/*`, not decodable, or a format not accepted for this kind (`extras.accepted`) |
| `INVALID_IMAGE` | 422 | Empty or corrupt file |
| `IMAGE_DIMENSIONS` | 422 | A side below 16 or above 4096 px |
| `OBJECT_STORE_UNAVAILABLE` | 503 | Object storage not configured or not reachable (the rest of branding still works) |

**Assets** are content-addressed: stored at `tenants/<tenant>/<kind>-<hash>.png` in the `wms-branding` bucket and served at `/api/platform/v1/assets/<kind>-<hash>.png` with `Cache-Control: public, max-age=31536000, immutable`, `Content-Security-Policy: default-src 'none'; sandbox` and `Vary: Host, X-Forwarded-Host`. The tenant is resolved like bootstrap; any name other than that tenant's current file is `404 ASSET_NOT_FOUND`, so a new upload means a new URL and old URLs stop working.

**Themes.** A theme is design tokens only (colours, radii, fonts, base size, light/dark): no free-form CSS. The library is the built-in presets `light`, `dark` and `contrast` (read-only) plus up to 50 saved themes per tenant (`platform.themes`, names unique ignoring case and surrounding spaces). `GET /themes` → `{default_theme_id, items: [{id, name, preset, theme, version}]}`, presets first. `POST /themes` and `PUT /themes/{id}` take `{name (1–60), theme}`; `PUT` needs the theme's `version` in `If-Match`. The default theme's tokens are copied into the branding record (so bootstrap and the sign-in page read one row): `PUT /themes/default {theme_id}`, and editing the default theme, update it and emit `platform.branding_updated` with `changed: ["theme"]`. Every write locks the branding row first.

| Code | Status | When |
|------|--------|------|
| `PRESET_READ_ONLY` | 409 | Changing or deleting a built-in theme |
| `THEME_IS_DEFAULT` | 409 | Deleting the default theme |
| `DUPLICATE_NAME` | 409 | Another saved theme has the name |
| `THEME_LIMIT` | 409 | 50 saved themes already (`extras.max`) |
| `THEME_NOT_FOUND` | 404 | Unknown id |

The web app serves the active theme as its own stylesheet, `GET /bff/theme.css` (`text/css`, `private, no-cache`, `ETag`, `Vary: Cookie`): the theme in the user's `wms_theme` cookie if they are signed in and it still exists, else the organisation default. Pages link it; no theme CSS is written inline. Structural CSS lives in `apps/web/src/styles/*.css` and uses only the token variables.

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
| GET/POST | `/api/catalog/v1/skus` | List (`q` also matches the GTIN, `status`, `tracking_mode`, `category`, `gtin`) / create. `gtin` is the optional barcode number on supplier packs (8, 12, 13 or 14 digits, check digit verified, stored as 14 digits, unique per tenant: `409 GTIN_TAKEN`); receiving looks up a scanned label's GTIN with it |
| GET/PATCH | `/api/catalog/v1/skus/{id}` | Detail / update policies |
| GET | `/api/catalog/v1/skus/categories` | Distinct categories in use (for pickers) |
| POST | `/api/catalog/v1/admin/resend` | Admin: re-announce every catalog record (`catalog.<aggregate>_updated` with the current version; facilities parents first) so the copies in other services repair themselves; `202 {counts, total}` |

**Lists** return `{ items, total, limit, offset }` (`limit` 1..200, default 50). `q` matches code or name (case-insensitive, `%`/`_` taken literally). Facility and store lists also take `id` (repeat it, up to 200) to look up given records whatever their status.

**Roles.** Reads: every tenant role incl. `service_worker`. Writes to facilities, stores, kinds, departments and UoMs: `tenant_admin`, `platform_admin`. SKU writes: those plus `supervisor`. Facility reads are limited to the caller's facility scopes (`*` sees everything); creating or moving a facility to the top level needs `*`.

**Concurrency.** Every record has `version`; responses carry `ETag: "<version>"`. A PATCH may send `If-Match: "<version>"` → `412 VERSION_MISMATCH` when stale, `400 INVALID_IF_MATCH` when malformed. Without `If-Match` the last write wins. A PATCH that changes nothing does not bump the version or emit an event.

**PATCH bodies** reject unknown and immutable fields with `422` (facility/UoM/kind `code`, SKU `sku_code`, `tracking_mode`, `base_uom_id`, UoM `decimal_places`). `null` is only accepted for nullable fields (`NULL_NOT_ALLOWED` otherwise).

**Error codes** (`extras` in brackets):

| Code | Status | When |
|------|--------|------|
| `FACILITY_CODE_TAKEN`, `STORE_CODE_TAKEN`, `STORE_KIND_CODE_TAKEN`, `DEPARTMENT_CODE_TAKEN`, `UOM_CODE_TAKEN`, `SKU_CODE_TAKEN` | 409 | Duplicate code in the tenant |
| `PARENT_NOT_FOUND`, `PARENT_INACTIVE`, `INVALID_PARENT_TYPE`, `INVALID_FACILITY_TYPE`, `FACILITY_CYCLE` | 404/409/422 | Hierarchy rules |
| `FACILITY_HAS_ACTIVE_CHILDREN` | 409 | Deactivate children first |
| `FACILITY_HOLDS_STOCK`, `STORE_HOLDS_STOCK` | 409 | The facility (or anything inside it) or store still holds stock or expects a transfer in transit; move or use it first. Catalog knows from `inventory.position_changed` (`catalog.stock_positions`) |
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
All reads are open to every tenant role and filtered to the caller's facility scope. `facility_id` filters mean "this facility and everything below it"; list endpoints accept it repeated (up to 50) for several facilities, which is how the web app's top-bar facility picker narrows every list. Quantities are decimal strings; responses always carry 6 decimals (`"12.500000"`). Lists use the `{items, total, limit, offset}` page shape.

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
| GET | `/api/inventory/v1/insights/skus/summary` | SKU trends from the ledger. `bucket` = `day` \| `week` \| `month` (weeks start on Monday, UTC), `from`/`to` (default the last 90 days), `facility_id`, `sku_id`. `totals`: SKUs in stock / moved / idle / waiting for QC, batches expiring within 30 days and expired, and counts of receipts, uses, QC rejections, transfers and corrections. `trend`: those counts per period; with `sku_id` also the quantities and the stock level at the end of each period (`RANGE_INVALID`, `RANGE_TOO_LONG` above 400 periods) |
| GET | `/api/inventory/v1/insights/skus` | One row per SKU: `on_hand`, `available`, `pending_qc`, and for the range `received`, `consumed`, `rejected`, `reject_rate`, `net_change`, `daily_use`, `days_of_cover` (on hand ÷ daily use), `last_movement`, `trend` (stock level per period). Same range parameters; `sort`, `filter`, paging |
| GET | `/api/inventory/v1/insights/facilities/summary` | Facility trends from the ledger; each facility rolls up everything inside it. Same range parameters, plus `focus_id` (default all facilities). `totals`: SKUs and items held, items waiting for or failed QC, batches expiring within 30 days and expired, and counts of receipts, uses, QC rejections, transfers in and out, corrections and all movements. `trend`: the counts per period. `busiest`: the six busiest facilities one level below the focus, with movements per period. `focus` and `trail` (its parents, outermost first). `FACILITY_NOT_FOUND` (404) |
| GET | `/api/inventory/v1/insights/facilities` | One row per facility one level below `parent_id` (default the top level), each including what is inside it: `children`, the held and movement figures above, `share` of all movements at that level, `last_movement`, `trend` (movements per period). Rows outside the caller's facility scope appear only when they hold or moved stock the caller can see. Same range parameters; `sort`, `filter`, paging |

Not built yet: `/dashboard` (aggregates for the overview page).

### Transactions

`POST /transactions` takes one transaction of a given `kind` with 1–500 `lines` and posts it atomically: every line succeeds or nothing is stored. Common fields: `idempotency_key` (8–128 of `A-Za-z0-9._:-`, unique per tenant), optional `document_type` + `document_id` (together), optional `reason`.

| `kind` | Who may post | Line fields | Effect |
|---|---|---|---|
| `receipt` | `service_worker` | `sku_id`, `facility_id`, `store_id`? (default store), `supplier_id`, `quantity`, `lot_code`?, `expiry_date`?, `block_size`?, `groups`? `[{quantity, expiry_date}]`, `unit_expiry`? `[date]`, `supplier_code`?, `supplier_raw`?, `override_reason`? + `override_by`? | Creates lots, packs, groups or units (see the data model; packs of `block_size`, default the SKU's usual pack size, the last pack holding the rest). Stock lands in `pending` when the SKU requires QC, otherwise `passed`. A `supplier_code` needs the line to make one lot or exactly one pack (`422 SUPPLIER_CODE_ONE_PACK`); one already received from that supplier is `409 DUPLICATE_SUPPLIER_CODE` unless the line carries a supervisor's `override_reason` |
| `qc` | `service_worker` | `stock_item_id` or `pack_id`, `facility_id`, `store_id`, `quantity`? (item only; default all pending), `decision` `pass` \| `fail`, `reason_code`? | Moves pending stock to `passed` or `failed` |
| `consumption` | `service_worker` | `stock_item_id`, `facility_id`, `store_id`, `quantity`, `reservation_id`? | Takes passed, unexpired stock from an allocatable store; with a reservation it uses the reserved part first |
| `adjustment` | admins, `supervisor`, `service_worker` | `stock_item_id`, `facility_id`, `store_id`, `qc_status`, `delta` (signed, not zero), `expected` (optional) | Corrects a quantity; `reason` is required. With `expected` (the quantity the count was made against), the line is refused with `STOCK_CHANGED` (409, `code`, `expected`, `current`) when the holding no longer matches |
| `serialize` | `service_worker` | `stock_item_id` (a serialize-on-demand group), `facility_id`, `store_id`, `qc_status` (default `passed`), `quantity` (units) | Splits units off the group as `{pack}-{n}`, numbering on from the highest index |
| `reserve` | `service_worker` | either a pick (`stock_item_id`, `facility_id`, `store_id`) or `sku_id` + `strategy`; `quantity` | Reserves available stock for the transaction's document (required) |
| `release` | `service_worker` | `reservation_id`, `quantity`? (default all open) | Gives reserved stock back |
| `transfer_out` | `service_worker` | `stock_item_id` or `sku_id` (free stock at exactly that position, earliest expiry first, expired included), `facility_id`, `store_id` (source), `to_facility_id`, `to_store_id`, `qc_status` (default `passed`), `quantity` | Takes the stock out of the source and records it in transit (`transit` in the response); needs a document |
| `transfer_in` | `service_worker` | `transit_id`, `re_qc` | Puts in-transit stock into its destination; with `re_qc`, passed stock of SKUs flagged `re_qc_on_transfer` arrives `pending`; needs a document |

`GET /api/inventory/v1/transit` lists stock in transit (filters `document_type`, `document_id`, `sku_id`, `status` default `in_transit`; visible when either end is in the caller's scope). A transaction may carry up to 10 000 lines (one per unit for QC decisions and transfers). `TRANSIT_NOT_FOUND` (404), `TRANSIT_CLOSED` and `TRANSIT_MISMATCH` (409) belong to the transfer kinds.

Workflow does not call this API: it publishes `workflow.posting_requested` with the same transaction body, and inventory answers with the event below or `inventory.posting_rejected` (see §5).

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
    { "kind": "lot", "stock_item_id": "...", "code": "LT-20261001-001", "pack_id": null, "pack_code": null,
      "facility_id": "...", "facility_code": "WH-01", "store_id": "...", "store_code": "MAIN",
      "expiry_date": "2026-11-01", "quantity": "80.000000" },
    { "kind": "expiry_group", "stock_item_id": "...", "code": "PK-000091-G1", "pack_id": "...", "pack_code": "PK-000091",
      "facility_id": "...", "facility_code": "WH-01", "store_id": "...", "store_code": "MAIN",
      "expiry_date": "2026-12-15", "quantity": "30.000000" }
  ]
}
```

Each pick is a lot, an expiry group or a serial unit; the pack itself is never a pick, but `pack_code` tells the operator which container to open. A pick can be passed unchanged to a `reserve` line.

Stores (custody units) are catalog APIs, see §3.

### Suppliers and their label formats (catalog, P2-Q03a)

Every goods receipt names its supplier. A supplier's `qr_profile` says how to read the code on its labels
(ADR-012); the code identifies one pack (or one delivery into a lot) at that supplier.

| Method | Path | Purpose |
|--------|------|---------|
| GET / POST | `/api/catalog/v1/suppliers` | List (`q`, `status`) / create (`code`, `name`, `contact_name`?, `email`?, `phone`?, `notes`?, `qr_profile`, default `opaque`). Writers as for SKUs; event `catalog.supplier_created` |
| GET / PATCH | `/api/catalog/v1/suppliers/{id}` | Read / change (`code` is immutable; `If-Match`); event `catalog.supplier_updated` |
| POST | `/api/catalog/v1/suppliers/{id}/parse` | Read a scan with the supplier's format: `{value}` → `code`, `lot`, `expiry_date`, `production_date`, `quantity`, `gtin`, `serial`, `sscc` (absent values are `null`). Any reader |
| POST | `/api/catalog/v1/suppliers/identify` | Which active suppliers' formats read a scan: `{value}` → `items: [{id, code, name, parser, parsed}]`, `url_template`/`regex` suppliers first, then `gs1` (several GS1 suppliers can all match); `opaque` suppliers are never suggested. Receiving uses it when the label is scanned before the supplier is chosen: one match sets the supplier, several are offered to choose from. Any reader |
| POST | `/api/catalog/v1/suppliers/qr-profile/test` | Same with a profile that is not saved yet: `{qr_profile, value}` (the supplier form's "Try a scan") |

| `parser` | Settings | `code` is |
|---|---|---|
| `opaque` | — | the whole scan |
| `gs1` | `identity`: `auto` (default), `sscc`, `gtin_serial`, `element_string` | `(00)…` (SSCC), `(01)…(21)…` (GTIN + serial), or every element in order. Reads human-readable `(01)…`, raw with FNC1/`<GS>` separators and Digital Link URLs; check digits of 00/01/02 are verified. Lot `10`, expiry `17` (else `15`), production date `11`, quantity `37`/`30`, else net weight `310n` |
| `url_template` | `template` with `{code}` and optionally `{lot}`, `{expiry}`, `{production_date}`, `{quantity}`; `date_format` | the `{code}` part |
| `regex` | RE2 `pattern` with a named group `code` and optionally the others; `date_format` | the `code` group |

`date_format` is one of `YYMMDD` (default), `YYYYMMDD`, `YYYY-MM-DD`, `DD/MM/YYYY`, `DD.MM.YYYY`; GS1 dates are
always `YYMMDD`. Scans are at most 512 characters. A scan that does not fit gives `422 QR_NOT_MATCHED` with
`extras.reason` = `length` \| `pattern` \| `code` \| `date` \| `quantity` \| `gs1_format` \| `check_digit`.
Other codes: `SUPPLIER_CODE_TAKEN` (409), `SUPPLIER_NOT_FOUND` (404).

Inventory keeps every received supplier code: `GET /api/inventory/v1/supplier-codes?supplier_id=&code=&raw=`
(newest first, tenant-wide) answers where a code was received before; the receipt form uses it to warn before
saving. The QR service resolves a supplier code (by raw scan or code) to its pack or stock item;
`409 AMBIGUOUS_SUPPLIER_CODE` (`extras.candidates`) when a supervisor allowed it more than once.

## 5. Workflow APIs

Served under `/api/workflow/v1` (built in P2-F01–F04).

**How documents change stock.** Workflow never writes stock. An action that changes stock (post, complete,
approve, fulfil, ship, receive, cancel an approved issue) returns `202` with the document in a waiting
status and publishes `workflow.posting_requested` with one inventory transaction (idempotency key
`wf:<document id>:<action>:<attempt>`; the envelope actor is the user). Inventory posts it, recording that
user, and answers with the transaction's normal event, or with `inventory.posting_rejected` carrying the
problem code. The document then moves on, or returns to where it was with the problem in `last_error`
(retrying makes a new attempt). Answers with any other key are ignored. Every status change is published as
`workflow.document_status_changed`. Clients poll the document (or follow the status events).

**Roles.** Read: every role. Create, edit, post, fulfil, ship, receive: admins, supervisor, operator and the
service account. QC decisions: admins, supervisor, quality_inspector and the service account. Approvals:
admins and supervisor (a route may require tenant_admin). Routes: tenant and platform admins. Documents are
limited to the caller's facility scope (a transfer: either end; shipping needs the source, receiving the
destination). `If-Match` is optional on every change; responses carry `ETag`. List filters `facility_id`
may be repeated (up to 50); each means that facility and everything below it.

| Method | Path | Purpose |
|--------|------|---------|
| POST / GET | `/receipts` | Create a draft (`facility_id`, `supplier_id` (an active supplier), optional `store_id` (default store), `source_ref`, `notes`, lines as inventory receipt lines without the position and supplier; per line `supplier_code`?, `supplier_raw`?, `override_reason`?) / list (`status`, `facility_id`, `supplier_id`, `q` also matches the supplier) |
| GET / PUT | `/receipts/{id}` | Read (supplier, lines, created packs, items and supplier codes, `inspection_id`) / replace while `draft`. A repeated supplier code within one receipt is `422 DUPLICATE_SUPPLIER_CODE` (`extras.line`, `first_line`). Only supervisors and admins may set an `override_reason` (`403 OVERRIDE_NOT_ALLOWED`); the server records them as `override_by`, and an override survives when someone else saves the draft again unchanged |
| POST | `/receipts/{id}/post` | `draft → posting → posted` (inventory `receipt`); stock arriving `pending` opens an inspection. `422 SUPPLIER_REQUIRED` for an old draft without a supplier, `409 SUPPLIER_INACTIVE` |
| POST | `/receipts/{id}/cancel` | Cancel a draft |
| POST / GET | `/issues` | Create a draft (`facility_id` (and below), optional `store_id`, `strategy` fefo\|fifo, `cost_center`, `needed_by`, lines `{sku_id, quantity}`, each SKU once) / list |
| GET / PUT | `/issues/{id}` | Read (lines, reservations, `consumed`: per stock item the code, kind, SKU, place, quantity issued and expiry, from `inventory.stock_consumed`) / replace while `draft` |
| POST | `/issues/{id}/submit` | `draft → submitted`; when the tenant needs no approval (settings), `draft → reserving → approved` at once |
| POST | `/issues/{id}/approve` | Supervisor: `submitted → reserving → approved` (inventory `reserve`; what was approved is what will be issued). Not on one's own issue unless the tenant allows it (`SELF_APPROVAL`). Sets `reserved_until` when the tenant has a hold limit |
| POST | `/issues/{id}/fulfill` | `approved`/`partially_fulfilled` → `fulfilling` → `fulfilled`. Body `{only_picked: true}` consumes only what was picked by scanning; the rest stays reserved and the issue becomes `partially_fulfilled` (`NOTHING_PICKED`) |
| POST | `/issues/{id}/close` | `partially_fulfilled → releasing → closed`: the rest of the reservations is given back |
| POST | `/issues/{id}/extend` | Supervisor: `{days}` (1–90) added to `reserved_until` (`NO_HOLD_LIMIT` when held until used) |
| POST | `/issues/{id}/cancel` | `draft`/`submitted` → `cancelled`; `approved` (supervisor) → `releasing → cancelled` |
| PUT | `/issues/{id}/wastage` | Operator, `If-Match`: once something was issued (`partially_fulfilled`, `fulfilled`, `closed`), record or correct how much was really wasted, `{lines: [{line_no, wasted_quantity, notes?}]}`. No stock moves (the issued quantity already includes it); every change is kept in `issue_wastage_records` (`UNKNOWN_LINE`, `WASTAGE_TOO_LARGE` when above what was issued) |
| GET | `/reports/wastage` | Expected against actual wastage. `group` = `material` (per SKU) \| `product` (per recipe output) \| `line` (each issued request line); `facility_id`, `from`/`to` (date last issued); `sort`, `filter`, paging. Expected = recipe wastage × issued ÷ requested. Lines with nothing recorded count in `unrecorded` and are left out of `variance` and `rate` |
| GET | `/insights/suppliers/summary` | Supplier trends from posted receipts (by the day they were posted) and the decided lines of their completed inspections. `bucket` = `day` \| `week` \| `month`, `from`/`to` (default the last 90 days), `facility_id`, `supplier_id`. `totals` (suppliers, receipts, receipt lines, SKUs, `inspected` and `rejected` items, `pass_rate`), `trend` per period, top 10 rejection `reasons`; with `supplier_id` also `skus` (received, inspected, failed, `reject_rate`). QC decides each stock item (lot, bag or unit) on its own, so one receipt line can give many inspected items; an item counts as rejected when any of it failed (`RANGE_INVALID`, `RANGE_TOO_LONG`) |
| GET | `/insights/suppliers` | One row per supplier that delivered in the range: receipts, `share` of all receipts, lines, SKUs, inspected, rejected, `pass_rate`, `delivery_days` (average days between delivery days, empty until two different days), first and last delivery, `trend` (receipts per period). Same range parameters; `sort`, `filter`, paging |
| GET | `/insights/production/summary` | Consumption and wastage from issued request lines (by the day they were last issued), grouped by the product the recipe makes. Same range parameters, plus `product_id` or `no_product=true` (requests without a recipe). `totals` (requests, products, materials, lines, lines with wastage recorded, lines `over_expected`, average `expected_rate` and `actual_rate`), `trend` per period, `over_plan` (the eight materials wasted most above the recipe, in percentage points); when focused also `materials` and `product` (planned and made). Rates are per line, as a share of what was issued, so they compare across units; quantities are never added across SKUs |
| GET | `/insights/production` | One row per product (and one for requests without a recipe): requests, planned and made quantity, materials, lines, recorded, `over_expected`, `expected_rate`, `actual_rate`, `gap` (actual minus expected, percentage points), `last_issued`, `trend`. Same range parameters; `sort`, `filter`, paging |
| GET | `/insights/inspectors/summary` | Supervisors and administrators only. Every QC decision (receipts and transfers) by the day it was made; optional `user_id`. `totals`: inspectors, decisions, rejecting decisions and `reject_rate`, `corrections` (a decision on an item already decided), share made by scanning, average `wait_hours` (inspection opened to an item's first decision), inspections completed; without `user_id` also the current backlog (open inspections, items to decide, oldest open hours). `trend`, `channels` (form, all at once, scan), top 10 rejection `reasons` |
| GET | `/insights/inspectors` | Supervisors and administrators only. One row per person who decided: decisions, rejects, `reject_rate`, corrections, `scanned`, `wait_hours`, inspections, `active_days`, `last_decision`, `trend`. Names come from `workflow.people`, which records the token's display name whenever someone decides; people who have not decided since show only their user ID. Same range parameters; `sort`, `filter`, paging |
| GET / POST | `/transfer-routes` | List (templates are created on first use) / add a route |
| GET / PUT | `/transfer-routes/{id}` | Read / replace (open transfers keep the controls they were created with) |
| POST / GET | `/transfers` | Create a draft (`from_facility_id`, `from_store_id`, `to_facility_id`, `to_store_id`, `reason`, lines `{sku_id, stock_item_id?, qc_status, quantity}`); the route and `kind` are chosen here / list (`status`, `awaiting_approval=true` = drafts whose route needs an approval, `facility_id` = either end, `q`) |
| GET / PUT | `/transfers/{id}` | Read (lines, what is in transit, `inspection_id`) / replace while `draft` |
| POST | `/transfers/{id}/approve` | When the route requires it: `draft → approved` |
| POST | `/transfers/{id}/ship` | `draft`/`approved` → `shipping → in_transit` (inventory `transfer_out`) |
| POST | `/transfers/{id}/receive` | `in_transit → receiving → received` (inventory `transfer_in`; with the route's re-QC, an inspection opens). Body `{only_confirmed: true}` receives only what was confirmed by scanning; the rest stays in transit (`NOTHING_CONFIRMED`) |
| POST | `/transfers/{id}/cancel` | Cancel before shipping |
| POST / GET | `/corrections` | Operators: create a draft stock correction (`facility_id`, `reason_code` = `count_difference` \| `damaged` \| `expired` \| `lost` \| `found` \| `data_entry` \| `other`, `notes` (required for `other`), up to 500 lines `{stock_item_id, facility_id, store_id, qc_status, expected, counted}`, one per position; every line inside the header facility, `OUTSIDE_FACILITY`; a serial unit counts 0 or 1) / list (`status`, `reason_code`, `facility_id`, `q`, sort, paging) |
| GET / PUT | `/corrections/{id}` | Read / replace while `draft` |
| POST | `/corrections/{id}/submit` | `draft → submitted`; needs lines (`NO_LINES`) and at least one difference (`NO_CHANGE`) |
| POST | `/corrections/{id}/withdraw` | The author only (`NOT_AUTHOR`): `submitted → draft`, e.g. to recount |
| POST | `/corrections/{id}/approve` | Supervisors and admins, not one's own unless the tenant allows it (`SELF_APPROVAL`): `submitted → posting → posted` (202; inventory `adjustment` with `delta = counted − expected` and `expected` per line, reason `SC-… <reason>: <notes>`). If inventory refuses (e.g. `STOCK_CHANGED`), the correction returns to `submitted` with `last_error` |
| POST | `/corrections/{id}/reject` | Supervisors and admins: `submitted → rejected`, body `{note}` (shown to the author) |
| POST | `/corrections/{id}/cancel` | From `draft` or `submitted` |
| POST / GET | `/dispatches` | Create a draft delivery note for a started customer order (`customer_order_id`, `facility_id`, `store_id`, lines `{order line, quantity}` within what the line has open) / list (`status`, `customer_order_id`, `facility_id`, `q`) |
| GET / PUT | `/dispatches/{id}` | Read (lines, allotted stock, what left) / replace while `draft` |
| PUT | `/dispatches/{id}/transport` | Mode, vehicle, transporter (and GSTIN), distance; until dispatched (used on the e-way bill) |
| POST | `/dispatches/{id}/reserve` | `draft → reserving → ready` (inventory `reserve`, FEFO); pick by scanning (`POST /scan/dispatch-pick` with `dispatch_id`) |
| POST | `/dispatches/{id}/dispatch` | `ready → dispatching → dispatched` (202; inventory `dispatch`: the stock leaves); publishes `workflow.dispatch_posted` |
| POST | `/dispatches/{id}/cancel` | `draft` → `cancelled`; `ready` → `releasing → cancelled` |
| POST | `/cycle-counts` … | Later (scheduled cycle counts) |

**Transfer routes.** A route selects source and destination by store kind, store and/or facility subtree
(empty = any) and carries `requires_approval_role`, `re_qc`, `allow_reverse`, `enabled`. The strictest
matching route applies (approval role, tenant_admin first; then re-QC; then code). Templates per tenant:
storehouse → production store; production store ⇄ production floor; storehouse → storehouse; any → archive
and archive → any (both need a supervisor). Taking stock out of a non-allocatable store needs a `reason` and
a supervisor or admin.

**Reservation holds.** With `reservation_hold_days` > 0, an approved issue carries `reserved_until`. A sweeper
inside the service (every minute, `SKIP LOCKED`, safe with several instances) releases the reservations of
issues whose hold ran out: `releasing`, then `expired` when nothing was issued, else `closed`.

**Error codes.** `NO_LINES`, `INVALID_STATUS`, `NO_TRANSFER_ROUTE`, `APPROVAL_REQUIRED`,
`APPROVAL_NOT_REQUIRED`, `SELF_APPROVAL`, `QC_BY_OTHER_USER`, `REASON_REQUIRED`, `ROLE_NOT_ALLOWED`,
`DUPLICATE_SKU`, `NOTHING_RESERVED`, `NOTHING_PICKED`, `NOTHING_CONFIRMED`, `NO_HOLD_LIMIT`,
`UNDECIDED_LINES`, `UNDECIDED_COUNT_CHANGED`, `DECISION_TOTAL_MISMATCH`, `LINE_NOT_FOUND`,
`FIELD_NOT_APPLICABLE`, `QUANTITY_PRECISION`, `SERIAL_QUANTITY`, `NO_CHANGE`, `NOT_AUTHOR`, `OUTSIDE_FACILITY`, `UNKNOWN_LINE`, `WASTAGE_TOO_LARGE`, `RANGE_INVALID`, `RANGE_TOO_LONG`, `DUPLICATE_CODE`, `*_NOT_FOUND` (422 when a SKU, facility or
store is not in workflow's copy of the catalog yet), `*_INACTIVE`, `VERSION_MISMATCH`. Inventory's refusals
arrive in `last_error.code` with inventory's codes.

### 5a. Workflow settings (per tenant)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/workflow/v1/settings` | Every role: the tenant's controls (defaults until an admin saves them); `ETag` |
| PUT | `/api/workflow/v1/settings` | Tenant admin: replace them (`If-Match`; 412 on a stale version) |
| GET / PUT | `/api/workflow/v1/numbering` | Document prefixes (receipt, inspection, issue, production, transfer); PUT is admin-only with `If-Match`; 422 `PREFIX_DUPLICATE` when two match |
| GET / PUT | `/api/inventory/v1/numbering` | Stock code formats (pack, group, unit, lot); same rules (pack ≠ lot, group ≠ unit) |
| GET | `/api/inventory/v1/stock-items?document_id=` | The codes a receipt or production brought in, with quantity received and on hand by QC status |
| GET | `/api/workflow/v1/inspections/{id}/lines?stock_item_id=` | Inspection lines of up to 200 given stock items (repeat the parameter) |
| GET | `/api/workflow/v1/people?id=` | Names for up to 200 user ids that workflow documents record (`created_by`, `approved_by`, `decided_by`, …) as `{user_id: name}`; unknown ids are left out. Workflow keeps the name from the token of everyone who writes a document (`workflow.people`); ids starting `system:` are services |

| Field | Default | Meaning |
|-------|---------|---------|
| `require_issue_approval` | `true` | Issues wait for a supervisor's approval; off = submitting reserves at once |
| `allow_self_approval` | `false` | Whoever created an issue (or transfer needing approval) may approve it |
| `qc_by_other_user` | `true` | The person who posted the stock may not decide its QC |
| `reservation_hold_days` | `0` | Days an approved issue holds its stock (0 = until used); see the sweeper above |
| `email_approvals` | `true` | E-mail supervisors and tenant admins of the facility when an issue, correction or transfer waits for approval (not the author unless self-approval is allowed) |
| `email_qc` | `true` | E-mail quality inspectors and supervisors when received stock waits for QC |
| `email_outcomes` | `true` | E-mail the author when someone else approves, rejects (with the note) or cancels their document |
| `email_qc_failures` | `true` | E-mail the person who received the stock when QC rejects some of it |

### 5b. Scan actions

Under `/api/workflow/v1/scan`. The scanner first resolves the code with the QR service (§6); these endpoints
then act on the document the operator is working on. Stock never changes here: the documents post to
inventory as usual.

Every scan needs an `Idempotency-Key` header (8–128 of `A-Za-z0-9._:-`, one per scan, made by the device).
A repeat with the same key and body returns the stored result with `Idempotent-Replayed: true`, so an offline
queue may resend safely; the same key with a different body or user is `409 IDEMPOTENCY_KEY_REUSED`. Refused
scans are not stored. Every body has `code` (as printed on the label) and optional `scanned_at` (device time).

| Method | Path | Body | Effect |
|--------|------|------|--------|
| POST | `/scan/qc` | `inspection_id?` (default: oldest open inspection holding the code), `decision` pass\|fail, `quantity?` (fail part of one item; the rest passes), `reason_code` (needed to fail), `notes?` | Decides the inspection lines the code stands for (a pack code = all its lines). Same QC role and `qc_by_other_user` rules as the table |
| POST | `/scan/pick` | `issue_id`, `quantity?` (default: all left) | Marks reserved stock as picked; `fulfill {only_picked}` consumes it |
| POST | `/scan/transfer-add` | `transfer_id`, `stock_item_id`, `sku_id`, `quantity`, `qc_status` | Adds a line to a draft transfer |
| POST | `/scan/transfer-confirm` | `transfer_id` | Confirms in-transit stock arrived; `receive {only_confirmed}` takes it in |
| GET | `/scan/log?document_type=&document_id=&limit=` | | Scans recorded on a document, newest first (audit); a plain array |

Results: `{action, code, document_type, document_id, number, status, version, detail}`. Codes: `NOT_IN_QC`,
`NOT_RESERVED_FOR_ISSUE`, `NOT_IN_TRANSIT`, `ALREADY_PICKED`, `PICK_TOO_LARGE`, `QUANTITY_TOO_LARGE`,
`SCAN_TOO_BROAD` (a quantity needs the code of one stock item).

## 6. QR APIs

Served by `svc-qr` under `/api/qr/v1`. It keeps a read model of codes (packs, lots, expiry groups, serial
units, SKUs, facilities, stores) from the catalog, inventory and workflow topics, and never changes stock.

**Payload.** A label's QR holds `<scheme><target>/<code>`, e.g. `wms://item/PK-000001-U2`. The scheme is the
tenant's `qr_uri_scheme` (from `GET /api/platform/v1/tenants/me`); targets are `item`, `sku`, `facility`,
`store`. A bare code (typed, or a keyboard-wedge scanner without the prefix) is also accepted and looked up
across the targets.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/resolve?value=` | What a scanned value is: `target`, `kind`, `code`, `sku`, `pack_code`, `unit_index`, `expiry_date`, a pack's `contents`, the `positions` holding it in the caller's facility scope, open `documents` (reserved for an issue, in transit), and the `actions` the caller may take now (`qc`, `pick`, `transfer_add`, `transfer_confirm`, `print_label`, each with the document and ids needed). `422 INVALID_CODE` when the value is not a code at all, `404 CODE_NOT_FOUND` when nothing has that code |
| POST | `/labels` | Operator: what to print on each label and records the print (see below) |
| GET | `/labels/prints?code=&limit=&offset=` | Print history, newest first: `{id, layout, copies, codes, reprint, reason, printed_by, printed_at}`. A plain array, not a page |

**Labels.** Body `{values (1–500), layout: small|medium|large|sheet, copies (1–20), reason?}`. Returns
`{print_id, reprint, layout, copies, labels: [{target, kind, code, title, subtitle, uom, pack_code,
unit_index, expiry_date}]}`. The browser draws the QR codes and the tenant branding and prints with print CSS
(Save as PDF gives a PDF), so every script (Hindi, Arabic) renders. A stock label is a physical identity:
printing one again, or more than one copy, needs a `reason` (`409 REPRINT_REASON_REQUIRED` with the
`codes`); SKU and location labels print freely. Unknown values: `422 CODE_NOT_FOUND` with the `values`.

## 6b. QC APIs (workflow)

Inspections are opened automatically for stock that arrives `pending` (a posted receipt, a transfer received
with re-QC): one line per stock item and position.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/workflow/v1/inspections?status=open` | The QC queue (also `facility_id`, `source_id`, `q`, and `code`: inspections with a line for that stock code, so a scanned label finds its inspection) |
| GET | `/api/workflow/v1/inspections/{id}` | An inspection with its first lines, `line_count` and `decided_count` |
| GET | `/api/workflow/v1/inspections/{id}/lines?decided=&q=&limit=&offset=` | Page through the lines (`decided=false`: still to decide; `q`: stock code). Large receipts have thousands |
| PUT | `/api/workflow/v1/inspections/{id}/decisions` | Record `{line_no, passed_quantity, failed_quantity, reason_code, notes}` for some or all lines; the two must add up to the line quantity, a failure needs a `reason_code` |
| GET | `/api/workflow/v1/inspections/{id}/decisions` | Every decision recorded, oldest first, with who, when and how (`form`, `bulk`, `scan`); a plain array (audit) |
| POST | `/api/workflow/v1/inspections/{id}/decide-remaining` | `{decision: pass\|fail, expected_count, reason_code?, notes?}`: decides every undecided line in full. `expected_count` is the undecided count the user saw; `409 UNDECIDED_COUNT_CHANGED` if it moved |
| POST | `/api/workflow/v1/inspections/{id}/complete` | Every line decided: `open → posting → completed` (one inventory `qc` transaction) |
| POST | `/api/workflow/v1/inspections/{id}/cancel` | Cancel (the stock stays `pending`) |

Reason codes: `damaged`, `expired`, `wrong_item`, `contaminated`, `quantity_mismatch`, `documentation`,
`other`. With `qc_by_other_user` (default on), whoever posted the stock may not decide on it
(`403 QC_BY_OTHER_USER`). Scanning decisions: `POST /scan/qc` (§5b).

## 6c. Commerce APIs

Served by `svc-commerce` under `/api/commerce/v1` (R1-09 to R1-15). Commerce owns orders, bills, invoices,
payments and tax; it never changes stock. It learns about receipts, QC, production and dispatches from
`wms.workflow.events`, and keeps copies of the catalog and the tenant profile from their topics.

**Roles.** Read: admins, supervisor, purchasing, sales, accounts and viewer. Purchase orders: purchasing;
customer orders: sales; supplier bills: purchasing and accounts; payments, invoices, exports and e-invoice:
accounts. Admins and supervisor may do all of these and approve; nobody approves their own document unless
the tenant allows it (`SELF_APPROVAL`). Documents are limited to the caller's facility scope. Every change
takes an optional `If-Match`; responses carry `ETag`; lists take `sort`, `filter`, `limit`, `offset`. Every
document keeps a history (who, when, action, note), returned with it.

**Money.** Amounts are decimals in the document currency with an `exchange_rate` to the base currency
(`EXCHANGE_RATE_REQUIRED` for a foreign currency). Each line carries `tax_category`; the server prices and taxes
it (§ tax below) and returns per-component tax and totals.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/profile` | Legal name, country (tax regime) and base currency |
| GET | `/people?id=` | Names for up to 200 user ids that documents record (`created_by`, `approved_by`, history `actor`); unknown ids are left out. Commerce keeps the name from the token of everyone who acts (`commerce.people`) |
| GET / PUT | `/settings` | Commerce controls (see the table below), document prefixes and per-facility invoice prefixes (`PREFIX_DUPLICATE`) |
| GET / PUT | `/tax/regime` | The tenant's regime (seeded from the country pack on first read): categories with dated rates, components, regions / rename it or change invoice rounding |
| POST / PATCH | `/tax/categories`, `/tax/categories/{code}` | Add a category with its first rate (`TAX_CATEGORY_TAKEN`) / rename or (de)activate |
| POST | `/tax/categories/{code}/rates` | A new rate from a date on (`TAX_RATE_OVERLAP`) |
| PATCH | `/tax/rates/{id}` | Deactivate or reactivate a rate entered by mistake |
| PUT | `/tax/components`, `/tax/regions` | Replace how rates split by place of supply (`TAX_SHARES_INVALID`: shares of a rule must add to 100 %) / the regions (states) |
| GET | `/tax/preview` | The tax on an amount for a category between two regions on a date |
| POST / GET | `/purchase-orders` | Create a draft (supplier, facility, currency, expected date, lines `{sku_id, quantity, unit_price, tax_category}`) / list |
| GET / PUT | `/purchase-orders/{id}` | Read (lines with received, accepted, rejected and billed quantities; history) / replace while `draft` |
| POST | `/purchase-orders/{id}/submit` | `draft → submitted`, or straight to `approved` at or below `po_approval_threshold` |
| POST | `/purchase-orders/{id}/withdraw`, `/reject` | Author / approver: back to `draft` (reject needs a note) |
| POST | `/purchase-orders/{id}/approve`, `/send` | `submitted → approved`; `approved → sent` |
| POST | `/purchase-orders/{id}/cancel` | Before anything arrived (`ORDER_HAS_RECEIPTS`) |
| POST | `/purchase-orders/{id}/short-close` | Close an order whose rest will not come |
| POST / GET | `/supplier-bills` | Enter a supplier's invoice against a purchase order (`PURCHASE_ORDER_NOT_BILLABLE`, `DUPLICATE_SUPPLIER_INVOICE`) / list |
| GET / PUT | `/supplier-bills/{id}` | Read (lines, match per line, payments) / replace while `draft` |
| POST | `/supplier-bills/{id}/match` | Three-way match: `draft → matched` or `exception` (each line says why: price beyond `price_tolerance_pct`, quantity above accepted less billed, tax category differs) |
| POST | `/supplier-bills/{id}/reopen` | `matched`/`exception → draft` |
| POST | `/supplier-bills/{id}/approve` | `matched → approved`; an `exception` needs `reason` (`REASON_REQUIRED`); `BILL_MATCH_CHANGED` when the order moved since matching |
| POST | `/supplier-bills/{id}/cancel` | Without payments (`BILL_HAS_PAYMENTS`) |
| POST / GET | `/payments` | Record a payment (`direction` out\|in, party, date, method, amount, currency, reference, `allocations [{document_type, document_id, amount}]`) / list |
| GET | `/payments/{id}` | A payment with its allocations and what is on account |
| POST | `/payments/{id}/allocate` | Allocate what is left (`OVER_ALLOCATED`, `ALLOCATION_EXCEEDS_BALANCE`, `ALLOCATION_PARTY_MISMATCH`, `ALLOCATION_CURRENCY_MISMATCH`, `DOCUMENT_NOT_PAYABLE`) |
| POST | `/payments/{id}/cancel` | Release its allocations |
| GET | `/payments/ageing` | What is owed per party by days past due (`direction`, `as_of`): not due, 1–30, 31–60, 61–90, over 90, and what is on account |
| POST / GET | `/customer-orders` | Create a draft (customer, facility, currency, requested date, lines `{sku_id, quantity, unit_price, tax_category, mode from_stock\|make}`) / list |
| GET / PUT | `/customer-orders/{id}` | Read (lines with reserved, made, dispatched, invoiced; production issues; history) / replace while `draft` |
| POST | `/customer-orders/{id}/confirm` | Price, tax and credit check: `draft → confirmed`, or `submitted` when the tenant wants approval or the customer's exposure would pass their credit limit (the answer says why) |
| POST | `/customer-orders/{id}/withdraw`, `/approve`, `/reject` | As for purchase orders |
| POST | `/customer-orders/{id}/start` | `confirmed → in_progress`: workflow reserves `from_stock` lines and raises production issues from the active recipe for `make` lines (only semi-finished and finished SKUs are made, `NOT_MADE`) |
| POST | `/customer-orders/{id}/cancel` | Until something is dispatched (`ORDER_HAS_DISPATCHES`); workflow gives the stock back |
| GET | `/invoiceable-dispatches` | Posted dispatches with goods still to invoice (`customer_id`, `facility_id`) |
| POST / GET | `/sales-invoices` | Draft an invoice for up to 50 dispatches of one customer, facility and currency (`INVOICE_MIXED_CUSTOMERS`, `…_FACILITIES`, `…_CURRENCIES`, `NOTHING_TO_INVOICE`) / list |
| GET / PUT | `/sales-invoices/{id}` | Read (lines, tax, payments, e-invoice state, history) / redo a draft |
| POST | `/sales-invoices/{id}/issue` | Number (`INV/<fy>/<n>` per facility) and freeze; `INVOICE_OVER_DISPATCH` if someone else billed the goods first. B2B invoices of a registered seller then go to e-invoicing |
| POST | `/sales-invoices/{id}/cancel` | A draft anytime; an issued one without payments (`INVOICE_HAS_PAYMENTS`) and without a registered IRN (`EINVOICE_REGISTERED`) |
| GET | `/exports/invoices.csv`, `/exports/bills.csv`, `/exports/payments.csv` | Accounting exports for a date range (`from`, `to`, at most 366 days, `RANGE_TOO_LONG`) |
| GET | `/exports/gstr1.csv` | GSTR-1 style summary for the same range: one CSV whose `section` column is `b2b` (invoices by rate), `b2cs` (totals by place of supply and rate) or `hsn` (HSN summary) |

| Setting | Default | Meaning |
|---------|---------|---------|
| `po_approval_threshold` | `0` | Purchase orders above this total (base currency) need an approver; 0 = all |
| `over_receipt_tolerance_pct` | `0` | How much more than ordered a receipt may bring in |
| `price_tolerance_pct` | `0` | How far a bill's unit price may be above the order's and still match |
| `order_approval_required` | `false` | Every customer order waits for an approver, not only those over the credit limit |
| `allow_self_approval` | `false` | The author of a purchase order, bill or customer order may approve it |
| `default_payment_terms_days` | `30` | Due date when the party has no terms |
| `fiscal_year_start_month` | `4` | Start of the financial year (invoice series restart) |

**E-invoice and e-way bill (India).** Off until an administrator configures a GSTIN. Credentials are kept only
in OpenBao (`secret/wms/<env>/einvoice/<tenant>`, put there by operations); the API reports whether they
are present but never accepts or returns them. Registering an invoice and making e-way bills is done by a
consumer of `wms.commerce.commands`, so issuing an invoice never waits for the portal.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/einvoice/settings` | Accounts: per facility GSTIN, the saved settings and whether credentials are present |
| PUT | `/einvoice/settings/{gstin}` | Admins, `If-Match`: `{provider nic_irp\|gsp, gsp_name?, mode sandbox\|production, api_base_url?, enabled, eway_enabled, eway_threshold}` (`UNKNOWN_GSTIN`, `EINVOICE_NO_URL`, `EINVOICE_NO_CREDENTIALS` when switching on without credentials, `EWAY_NEEDS_IRN`) |
| POST | `/einvoice/settings/{gstin}/test` | Admins: authenticate with the portal; `{ok, error, duration_ms}`, logged as a `test` delivery |
| GET | `/einvoice/deliveries` | Every portal call, newest first (`kind`, `status`, `document_id`) |
| GET | `/sales-invoices/{id}/irp-json` | The invoice in the IRP schema as a download (`EINVOICE_INVALID` with `extras.problems`, e.g. a missing HSN or PIN code) |
| POST | `/sales-invoices/{id}/irn` | Enter an IRN registered on the portal by hand: `{irn (64 hex), ack_no, ack_date, signed_qr?}` (`EINVOICE_NOT_EXPECTED`, `IRN_IN_USE`) |
| POST | `/sales-invoices/{id}/einvoice/retry` | Send a `failed` invoice again (`EINVOICE_OFF`) |
| POST | `/sales-invoices/{id}/irn-cancelled` | Record that the IRN was cancelled on the portal, within 24 hours of acknowledgement (`EINVOICE_NOT_REGISTERED`, `IRN_CANCEL_WINDOW`) |
| GET | `/dispatches/{id}/eway` | A posted dispatch's goods value and e-way bill state |
| POST | `/dispatches/{id}/eway-bill` | Enter an e-way bill made on the portal: `{eway_bill_no (12 digits), eway_bill_date, valid_until?}` (`EWAY_EXISTS`) |
| POST | `/dispatches/{id}/eway-bill/retry` | Ask the portal again (`EWAY_NOT_READY` until the invoice has an IRN) |

Portal failures are kept on the document as `{code, message, retryable}`: `EINVOICE_UNREACHABLE`,
`EINVOICE_BAD_ANSWER`, `EINVOICE_BAD_KEY`, `DUPLICATE_IRN`, `EWAY_INVALID`, the portal's own error codes,
and `EINVOICE_UNAVAILABLE` once retries are exhausted (dead letter).

**Other error codes.** `INVALID_STATUS`, `NO_LINES`, `DUPLICATE_SKU`, `PRICE_REQUIRED`, `QUANTITY_PRECISION`,
`PLACE_OF_SUPPLY_UNKNOWN` (an address has no region), `TAX_CATEGORY_UNKNOWN`, `TAX_CATEGORY_MISSING`,
`TAX_RATE_MISSING` (no rate on the document date), `PO_LINE_NOT_FOUND`, `PO_LINE_REPEATED`, `ROLE_NOT_ALLOWED`,
`*_NOT_FOUND`, `*_INACTIVE`, `VERSION_MISMATCH`.

## 7. Auth-facing (Keycloak)

Not custom login APIs. Web uses OIDC Authorization Code + PKCE.

App may expose:

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/platform/v1/me` | Profile from JWT + local preferences |
| POST | `/api/notification/v1/test-email` | `tenant_admin`: queue a test e-mail (outbox, Kafka, consumer, SMTP); `202` with `event_id` |
| GET | `/api/notification/v1/deliveries` | `tenant_admin`: recent e-mail deliveries of the caller's tenant (`sent` / `failed` / `skipped` when nobody was found to mail) |

## 8. Events (outbox)

| Event | When |
|-------|------|
| `inventory.stock_received` | Receipt posted / scan received |
| `inventory.qc_passed` | QC cleared stock to available |
| `inventory.qc_failed` | QC rejected stock |
| `inventory.stock_consumed` | Issue fulfilled / scan consumed |
| `inventory.units_serialized` | Units of a serialize-on-demand pack got their own codes |
| `inventory.stock_reserved` / `inventory.reservation_released` | Stock reserved for a document / given back |
| `workflow.posting_requested` | A workflow document asks inventory to post one transaction (topic `wms.workflow.events`; payload `{transaction}`) |
| `inventory.posting_rejected` | Inventory refused a requested posting: `{idempotency_key, kind, document_type, document_id, status, code, detail, extras}`; nothing was posted |
| `inventory.transfer_shipped` | Inventory posted the out leg (`transfer_out`); the stock is in transit |
| `inventory.transfer_received` | Inventory posted the in leg (`transfer_in`) |
| `workflow.document_status_changed` | A receipt, inspection, issue or transfer changed status: `{document_type, id, number, status, previous_status}` |
| `inventory.adjusted` | Stock correction (cycle count or supervisor) |
| `inventory.position_changed` | After a posting, per facility and store it touched: `{facility_id, store_id, stock_items, in_transit, as_of}` (occupancy now; the latest `as_of` wins); catalog refuses to deactivate an occupied place |
| `platform.branding_updated` | Branding change |
| `commerce.purchase_order_changed` | A purchase order was created or changed (topic `wms.commerce.events`); workflow keeps a copy so receipts can name its lines |
| `workflow.po_line_progress` | Received, accepted and rejected quantity per purchase order line, after a receipt posts or QC completes |
| `commerce.customer_order_changed` | A customer order started, changed or was cancelled; workflow reserves stock and raises production issues |
| `workflow.customer_order_progress` | Reserved and made quantity per customer order line |
| `workflow.dispatch_posted` | A dispatch left: its lines and quantities, so commerce can mark the order dispatched and invoice it |
| `commerce.document_status_changed` | A purchase order, bill, payment, customer order or invoice changed status |
| `notification.notify` | Command (topic `wms.notification.commands`) from workflow: e-mail an audience (roles or users, limited to a facility) with a template. Notification finds the people in Keycloak; see `product/infra/kafka/topics.md` |
| `commerce.einvoice_requested` / `commerce.ewaybill_requested` | Commands (topic `wms.commerce.commands`, consumed by commerce itself): register an invoice / make an e-way bill on the portal |
| `catalog.<aggregate>_created` / `catalog.<aggregate>_updated` | Facility, store, store_kind, department, uom, sku, supplier or customer changed (topic `wms.catalog.events`). Payload is the full record plus `changed` (field names) on updates, so consumers can keep a local copy without calling back |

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
