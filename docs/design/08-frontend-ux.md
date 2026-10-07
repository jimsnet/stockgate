# 08 — Frontend UX (Next.js)

## 1. Application shape

- **Next.js App Router** (TypeScript).
- Deployable as `web` container (`node` server or standalone output).
- Talks only to gateway (`/api/...`); no direct DB.
- OIDC via Keycloak (BFF session pattern; tokens stay on the server, see [ADR-015](../adr/015-web-bff-session.md)).

## 2. Information architecture

| Route | Module | Notes |
|-------|--------|-------|
| `/` | Redirect to overview or login | |
| `/login` | Sign-in | Branding from bootstrap |
| `/app/overview` | Dashboard | Live metrics |
| `/app/inventory` | Inventory | Totals; batches and units (each with its receipt or production issue and inspection numbers); traceability (`?tab=trace&item=…`: a batch's origins, the raw material batches behind it and the products made from it, through every production step) |
| `/app/inventory/[skuId]` | SKU detail + history | |
| `/app/consumption` | Issues + allocation preview | A production issue records what it made; the output is received against the issue (and inspected when the product needs it) |
| `/app/inbound` | Receipts | Core ops |
| `/app/transfers` | Transfer orders | |
| `/app/facilities` | Warehouse tree | |
| `/app/scan` | QR resolve + lifecycle actions | received / transferred / QC / consumed |
| `/app/qc` | Quality check queue | Pass/fail pending inbound |
| `/app/print` | Label / print studio | Block + suffix item labels |
| `/app/cycle-counts` | Cycle counts | V1 |
| `/app/settings` | Branding, users, rules, locale | |
| `/app/procurement` | Reorder/PO light | Release 2 |

Sidebar labels and product title come from **i18n + branding config**, never hardcoded product names.

## 3. UX principles (productized)

1. **Scope first** — global facility scope controls lists and mutations.
2. **Preview before commit** — allocation preview pane before fulfill.
3. **Scan-friendly** — large inputs, keyboard wedge; scan drives receive / transfer / QC / consume.
4. **QC gate visible** — pending QC vs available clearly separated on inventory and dashboard.
5. **Print-friendly** — dedicated print CSS; hide app chrome.
6. **One job per view** — avoid dashboard clutter in operational screens.
7. **Empty/error states** — actionable, translated.

## 4. Component strategy

- Design-system primitives (accessible): buttons, dialogs, tables, forms.
- Prefer headless + tokens (e.g. Radix + CSS variables) for flexibility.
- Charts for overview only; ops pages prefer tables.
- No decorative “AI purple” or fixed brand fonts locked to a vendor look — **theme tokens** drive color/typography.

## 5. State & data fetching

- TanStack Query (or Next fetch + cache) against OpenAPI clients.
- Generated TypeScript client from service OpenAPI specs.
- Optimistic UI only for non-ledger actions; stock posts wait for server ack.

## 6. Settings & white-label surfaces

Settings must allow tenant admins to edit:

- Product display name, company name
- Logo / favicon upload (→ SeaweedFS via platform API)
- Theme tokens (primary, accent, surface, danger, radius, font pair)
- Default locale; enabled locales
- QR URI scheme

Documented in [Branding & Theming](09-branding-and-theming.md).

## 7. Accessibility & RTL

- WCAG 2.2 AA target for core flows.
- Arabic: `dir="rtl"` on `<html>` when locale is `ar`.
- Logical CSS properties (`margin-inline-start`, etc.).

## 8. Module mapping from legacy UX reference

| Legacy console view | Product Next.js module |
|---------------------|------------------------|
|----------------|----------------|
| Overview | `/app/overview` |
| Inventory | `/app/inventory` |
| Consumption | `/app/consumption` |
| Warehouses & locations | `/app/facilities` |
| Scan operations | `/app/scan` |
| QR & print studio | `/app/print` |
| Settings / inbound / transfers | First-class Release 1 routes |
| Procurement | Release 2 |

## Related

- [UI Specifications (shell, dashboard, responsive)](../mySpecs/UI_Specs.md)
- [Branding & Theming](09-branding-and-theming.md)
- [Internationalization](10-internationalization.md)
- [API Design](06-api-design.md)
