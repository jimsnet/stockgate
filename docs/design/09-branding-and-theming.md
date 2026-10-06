# 09 — Branding & Theming

## 1. Requirement

The solution must **not** hardcode any product name, company name, logo, or brand colors in application source or default UI copy that implies a fixed commercial brand.

All customer-visible brand elements are **configuration**.

## 2. Branding fields

| Field | Description |
|-------|-------------|
| `product_name` | Short product title in shell/nav |
| `company_name` | Legal/org name for footers/labels |
| `logo_url` | Primary logo (light/dark variants optional) |
| `favicon_url` | Browser icon |
| `qr_uri_scheme` | Prefix for QR payloads |
| `support_url` | Optional help link |
| `theme` | Token map (see below) |

Stored in `platform.tenant_branding`; assets in SeaweedFS/S3-compatible storage (bucket `wms-branding`, credentials from OpenBao `wms/<env>/s3`). Uploads are re-encoded as PNG and served from content-hashed, immutable URLs; SVG is not accepted. Default language and time zone live on `platform.tenants` but are edited with the same `PATCH /branding`. API details: [06 §2](06-api-design.md#2-platform-apis-svc-platform).

## 3. Theme tokens

Theme is a JSON object mapped to CSS variables at runtime:

```json
{
  "color": {
    "background": "#f7f8fa",
    "foreground": "#12141a",
    "surface": "#ffffff",
    "primary": "#0b6e4f",
    "primaryForeground": "#ffffff",
    "accent": "#c45d26",
    "muted": "#e8ebf0",
    "border": "#d5dae3",
    "danger": "#b42318",
    "success": "#1b7f4e",
    "warning": "#a15c00"
  },
  "radius": {
    "sm": "4px",
    "md": "8px",
    "lg": "12px"
  },
  "typography": {
    "fontSans": "\"IBM Plex Sans\", \"Noto Sans\", sans-serif",
    "fontDisplay": "\"IBM Plex Sans\", \"Noto Sans\", sans-serif",
    "baseSizePx": 16
  },
  "mode": "light"
}
```

Rules:

- Source components reference `var(--color-primary)`, never hex literals for brand colors.
- Neutral structural colors may use tokens only.
- Dark mode is optional via `mode` or parallel token sets `theme.light` / `theme.dark`.
- Avoid shipping a single locked “AI look”; defaults are neutral and overridable.

## 4. Bootstrap injection

On first load:

1. `GET /api/platform/v1/bootstrap?tenant=...` (or Host-based resolution).
2. Web sets:
   - `document.title` = product_name
   - favicon link
   - CSS variables on `:root`
   - React context for names/logo
3. Next.js metadata API uses bootstrap values where possible (edge cache carefully).

## 5. Labels & print

Print templates use `product_name`, `company_name`, and logo from branding.  
QR values use `qr_uri_scheme` — e.g. `{scheme}sku/{code}` — not a fixed vendor string.

## 6. Non-prod / seed defaults

Seed jobs (non-prod and initial single-tenant bring-up) use configurable values. **Agreed placeholders** (not hardcoded in UI components):

- `company_name`: `Flagestrator`
- `product_name`: `Stockgate`
- Hosts for bootstrap resolution: `localhost`, `stockgate.flagestrator.com`

Production may keep or change these via Settings → Branding. UI falls back to i18n `brand.productNameFallback` only if bootstrap fails, with a visible admin error.

## 7. Admin UX

Settings → Branding:

- Text fields for names (the QR scheme is shown read-only: printed labels depend on it)
- Image upload with preview and remove
- Theme editor (color pickers bound to tokens)
- Live preview panel
- Save → `platform.branding_updated` event → clients refetch

## Related

- [ADR-005](../adr/005-white-label-config.md)
- [Frontend UX](08-frontend-ux.md)
