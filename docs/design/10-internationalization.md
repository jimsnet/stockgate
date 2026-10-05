# 10 — Internationalization (EN / HI / AR)

## 1. Scope

Support **English (`en`)**, **Hindi (`hi`)**, and **Arabic (`ar`)** across:

- Web UI strings
- Email/notification templates (V1+)
- Selected printable label captions
- API error codes mapped to client-side translations

**Not** translating customer master data (SKU names stay as entered) unless a future localization table is added.

## 2. Library choice

| Layer | Approach |
|-------|----------|
| Next.js | `next-intl` (App Router) or `react-i18next` — pick one in implementation; **recommend `next-intl`** |
| Python services | Machine-readable `code` fields; optional `Accept-Language` for rare server-rendered messages |
| Dates/numbers | `Intl` / Unicode CLDR; respect tenant timezone |

## 3. Message catalogs

```text
apps/web/messages/
  en.json
  hi.json
  ar.json
```

Namespace examples: `common`, `nav`, `inventory`, `consumption`, `inbound`, `transfers`, `scan`, `print`, `settings`, `errors`, `brand`.

Keys are semantic: `inventory.onHand`, not English sentences as keys.

## 4. Locale selection order

1. User profile preference (stored after login)
2. Tenant default locale
3. `Accept-Language`
4. Fallback `en`

Locale switcher in header; persists to user preferences API.

## 5. Arabic RTL

- When locale = `ar`, set `<html lang="ar" dir="rtl">`.
- Use logical CSS (`padding-inline`, `border-inline-start`, flex `start`/`end`).
- Mirroring: nav sidebar flips; icons that imply direction use RTL variants where needed.
- Numbers: use Arabic-Indic numerals only if tenant setting enables; default Western digits for warehouse clarity.

## 6. Hindi

- `lang="hi"`.
- Font stack must include **Noto Sans Devanagari** (self-hosted or system).
- Avoid truncating Devanagari in tight table columns; allow wrap.

## 7. Font loading

Bundle or self-host:

- Latin: configurable via theme `fontSans`
- Devanagari: Noto Sans Devanagari
- Arabic: Noto Sans Arabic

No single Google font hard-requirement in code beyond theme defaults.

## 8. Pseudo-localization & QA

- CI check: no missing keys across `en`/`hi`/`ar`.
- Visual QA checklist for RTL on overview, inventory table, forms, scan, print preview.
- Translators work from JSON or XLIFF export under `apps/web/messages/` (process owned with web workstream).

## 9. Content authoring rules

1. Use ICU message syntax for plurals/interpolation.
2. Do not embed product or company names in translation strings; use `{productName}` / `{companyName}` from branding.
3. Keep keys stable; change values, not keys, when wording improves.
4. Prefer short operator-oriented phrasing.
5. Error copy should explain next action (“Reduce quantity or change location”).
6. Translators must not translate SKU codes, lot codes, or QR payloads.
7. Every new UI string merges with complete `en` / `hi` / `ar` entries before merge to main. Placeholders must not ship in a release tag.

## 10. Product requirement

i18n for `en` / `hi` / `ar` is a **Release 1 ship requirement**, including RTL for Arabic and CI key-parity enforcement. Incomplete locale coverage blocks release.

## Related

- [Frontend UX](08-frontend-ux.md)
- [Branding](09-branding-and-theming.md)
- [Vision & journeys](01-vision-and-scope.md)
