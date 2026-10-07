# UI Specifications — Warehouse Management Platform

**Status:** Product standard (design)  
**Scope:** Web app shell, overview dashboard, navigation, visualization, empty/error states, **responsive (mobile / tablet / desktop)**  
**Related:** [Frontend UX](../design/08-frontend-ux.md) · [Branding & Theming](../design/09-branding-and-theming.md) · [i18n](../design/10-internationalization.md) · [Vision & journeys](../design/01-vision-and-scope.md)

---

## 0. Issues found in the prior draft

The previous `UI_Specs.md` was a set of **generative prompts**, not a specification. Problems:

| Issue | Why it fails as a product standard |
|-------|-------------------------------------|
| Prompt language (“Act as…”, “$30,000 SaaS”) | Not testable; not reviewable; not implementable as acceptance criteria |
| Generic SaaS dashboard bias | This product is **ops-first** (scan, QC, tables); charts are secondary |
| Implied fixed “premium” palette | Conflicts with **config-driven themes** (no hardcoded brand colors) |
| Asks for production code in a specs doc | Specs define behavior/constraints; code belongs in `apps/web` later |
| No breakpoints / touch / offline scan realities | Mobile & tablet are required for warehouse floors |
| No a11y, RTL, density, or role-based chrome | Required by product docs already accepted |
| Empty / sidebar / charts treated in isolation | Must fit one shell system and token model |

This document replaces that draft with a **normative UI standard**.

---

## 1. Design principles (normative)

1. **White-label first** — All chrome colors, radius, fonts, product name, and logo come from [theme/bootstrap tokens](../design/09-branding-and-theming.md). No fixed commercial brand look in source.
2. **Ops over ornament** — Prefer clear tables, status chips, and scan affordances over decorative dashboards. Charts appear on **Overview** only unless a module explicitly needs them.
3. **One job per view** — Do not pack stats, schedules, and secondary marketing into the first viewport of ops screens.
4. **Scope-first** — Global facility/warehouse scope is always visible and filters data.
5. **QC truth visible** — Pending QC vs Available must never be visually conflated (color + label + counts).
6. **Scan-ready** — Large tap targets, keyboard-wedge friendly focus, minimal chrome on `/app/scan`.
7. **Responsive by default** — Every Release 1 screen works on phone, tablet, and desktop (see §7).
8. **Accessible** — WCAG 2.2 AA for core journeys; full keyboard; visible focus; sufficient contrast from tokens.
9. **i18n & RTL** — Layouts use logical properties; Arabic `dir="rtl"` must not break shell or tables.
10. **Honest empty states** — Empty ≠ error; always say what to do next (translated).

### Explicitly out of style

- Purple-on-white / indigo glow “AI SaaS” defaults  
- Warm cream + terracotta cliché as a locked brand  
- Card-soup dashboards with 8+ KPI tiles and no hierarchy  
- Floating badges over primary content  
- Hardcoded product names in nav or empty-state copy (use `{productName}`)

---

## 2. Information architecture & shell

### 2.1 Regions

```text
┌──────────────────────────────────────────────────────────┐
│ Top bar: [Menu] Logo+productName · Scope · Locale · User │
├────────────┬─────────────────────────────────────────────┤
│ Sidebar    │ Main (page header + primary content)        │
│ (nav)      │                                             │
│            │                                             │
└────────────┴─────────────────────────────────────────────┘
```

| Region | Desktop | Tablet | Mobile |
|--------|---------|--------|--------|
| Sidebar | Expanded or collapsed (user preference) | Collapsed rail or drawer | Hidden → drawer |
| Top bar | Full | Full | Compact; scope may open sheet |
| Main | Fluid max-width container | Fluid | Full bleed with safe padding |

### 2.2 Navigation items (i18n keys, not hardcoded English labels)

Order (Release 1), grouped by business workflow under small section headings (dividers in the icon rail):
Overview · **Stock movement:** Inbound · QC · Inventory · Transfers · Consumption · **Scanning and labels:** Scan · Print · **Master data:** Products (SKUs) · Suppliers · Facilities · **Administration:** Operations settings · Settings  
(Release 2+: Cycle counts · Procurement)

Section tabs inside a module: Facilities → Locations · Stores; Operations settings → Approvals and controls · Departments · Store kinds; Settings → Units of measure · Branding · Themes · Language and time zone. Items, Facilities and Settings are visible to every signed-in role; edit controls only show for roles allowed to write (see API design §3).

Active route: token `primary` indicator (bar or bg), never a one-off hex.

### 2.3 Page header pattern

Every module page:

1. Title (i18n)  
2. One short supporting line (optional)  
3. Primary actions (right / end in LTR; mirrored in RTL)  
4. Filters row (scope already global; page filters secondary)

---

## 3. Overview dashboard blueprint

### 3.1 Purpose

Answer in &lt;5 seconds: **stock health, QC backlog, shortages, and what needs action**—for the current facility scope.

### 3.2 Layout (desktop / large tablet landscape)

```text
┌─ KPI row (4 max) ─────────────────────────────────────────┐
│ On-hand │ Available │ Pending QC │ Open issues/transfers  │
├──────────────────────────┬────────────────────────────────┤
│ Primary chart (trends)   │ Action queue (QC, shortages)   │
├──────────────────────────┴────────────────────────────────┤
│ Secondary: facility breakdown table OR compact bars       │
└───────────────────────────────────────────────────────────┘
```

**Rules**

- Maximum **4** KPI tiles on first viewport.  
- KPIs are **live aggregates** from APIs—never hardcoded.  
- Pending QC tile uses `warning` token; Available uses `success` or neutral+label; never identical styling.  
- Action queue is a list/table with deep links (not another chart).  
- No hero marketing imagery on the ops dashboard.

### 3.3 Tablet

- KPI row: 2×2 grid.  
- Chart stacked above action queue.  
- Tables remain horizontally scrollable inside a contained region if needed (with shadow hint).

### 3.4 Mobile

- KPI: horizontal snap carousel **or** 2×2 grid (prefer 2×2 for warehouse glances).  
- Chart: full width, reduced height (see §5).  
- Action queue first below KPIs if QC backlog &gt; 0 (priority over chart).  
- Facility breakdown: accordion or “Top 5” list, not wide multi-column table.

---

## 4. Data visualization standard

### 4.1 When to chart

| Use chart | Use table / list |
|-----------|------------------|
| Overview trends (7/30 day receipts, consumes) | Inventory lots, QC queue, issues, transfers |
| Simple distribution by facility (≤ 8 buckets) | Anything requiring scan, select, or row actions |

### 4.2 Chart style

- Library: one shared wrapper (e.g. Recharts or equivalent) behind a `Chart` component.  
- Colors: only CSS variables (`--color-primary`, `--color-accent`, `--color-muted`, semantic success/warning/danger).  
- Gridlines: subtle (`border` token at low opacity).  
- Typography: theme `fontSans`; no third display font locked in charts.  
- Legend: below or inline; wrap on small screens.  
- Tooltips: high contrast surface; readable in light/dark token modes.  
- Empty chart: use empty-state pattern (§6), not a blank axis.

### 4.3 Animation (allowed, constrained)

| Motion | Spec |
|--------|------|
| Entrance | Single opacity+translateY (≤ 240ms, ease-out) on first paint of chart container |
| Series draw | Optional path/length or bar grow ≤ 400ms; **respect `prefers-reduced-motion`** (instant final state) |
| Hover | Tooltip only; no bouncing markers |
| Route change | No staggered “celebration” animations on ops pages |

Charts must **reflow** on container resize (ResizeObserver / responsive container); do not assume fixed pixel width.

### 4.4 KPI tile anatomy

```text
Label (muted)
Value (dominant, tabular nums)
Delta / hint (optional, semantic color)
```

Touch target for tappable KPIs ≥ 44×44 px; entire tile is the hit area on mobile.

---

## 5. Theme & contrast (token-driven)

Do **not** ship a single fixed “premium palette” in code. Ship **default seed tokens** (neutral, operable) overridable in Settings.

### 5.1 Required token roles

See [Branding & Theming](../design/09-branding-and-theming.md). Minimum for UI chrome:

- `background`, `foreground`, `surface`, `muted`, `border`  
- `primary`, `primaryForeground`  
- `accent` (sparingly)  
- `danger`, `success`, `warning`  
- `radius.sm|md|lg`  
- `typography.fontSans`, `baseSizePx`

### 5.2 Contrast rules

- Body text vs background: ≥ **4.5:1**.  
- Large text / KPI values: ≥ **3:1**.  
- Interactive borders/focus: ≥ **3:1** against adjacent bg.  
- Do not convey QC state by color alone—always include text/icon.  
- Dark mode (if enabled via tokens): validate the same ratios; do not invert charts poorly.

### 5.3 Component styling baselines

| Component | Spec |
|-----------|------|
| Buttons | Primary / secondary / ghost / danger; min height 40px desktop, 44px touch |
| Inputs | 44px touch height on scan & mobile forms; visible label (not placeholder-only) |
| Tables | Sticky header on desktop; card-list alternative on mobile (§7) |
| Chips | Status: pending QC, available, in transit, failed—mapped to semantic tokens |
| Sidebar | Surface bg; active item primary subtle fill; collapse control keyboard-accessible |
| Modals / sheets | Dialog on desktop; **bottom sheet** preferred on mobile for confirmations |

---

## 6. Sidebar navigation interactions

### 6.1 States

| State | Width (LTR) | Behavior |
|-------|-------------|----------|
| Expanded | ~240–280px | Icon + label |
| Collapsed | ~64–72px | Icon only; tooltip on focus/hover |
| Drawer (mobile/tablet portrait) | Overlay 80–100% width max 320px | Focus trap; Esc / backdrop closes |

### 6.2 Motion

- Width/transform transition ≤ 200ms ease-in-out.  
- No layout thrash: main content margin/padding animates with sidebar or uses flexible grid.  
- `prefers-reduced-motion`: instant toggle.  
- Persist desktop collapsed preference in user prefs (API) or local only if logged-out.

### 6.3 Behavior rules

- Current section remains announced to AT (`aria-current="page"`).  
- Collapse control has accessible name (i18n).  
- In RTL, sidebar mirrors to the inline-end edge (logical `inset-inline-start`).  
- Scan route may auto-collapse sidebar on desktop to maximize viewport.

---

## 7. Responsive & device compatibility (normative)

### 7.1 Breakpoints

| Token | Width | Target devices |
|-------|-------|----------------|
| `sm` | &lt; 640px | Phones |
| `md` | 640–1023px | Large phones / small tablets |
| `lg` | 1024–1279px | Tablets landscape / small laptops |
| `xl` | ≥ 1280px | Desktop |

Use these consistently (Tailwind-aligned or CSS variables). Do not invent one-off breakpoints per page.

### 7.2 Layout strategies by breakpoint

| Pattern | `sm` / `md` | `lg`+ |
|---------|-------------|-------|
| Nav | Drawer | Sidebar |
| Data tables | **Stacked cards** or priority columns + “View details” | Full table |
| Filters | Bottom sheet / accordion | Inline filter bar |
| Primary actions | Sticky bottom bar (1 primary) or header overflow menu | Header button group |
| Split panes (e.g. allocation preview) | Stacked sections | Side-by-side |
| Print studio | Preview stacked; warn if print needs desktop | Multi-column preview OK |
| Scan | Full-screen-ish: camera/input dominant; actions as large bottom buttons | Input + side action panel |

### 7.3 Touch & input

- Minimum hit target **44×44 CSS px**.  
- Spacing between adjacent actions ≥ 8px.  
- Support keyboard wedge on Scan (focus lands in scan input on mount).  
- Avoid hover-only affordances; every hover action needs a touch equivalent.  
- Safe areas: respect `env(safe-area-inset-*)` on notched phones.

### 7.4 Performance on mobile networks

- Overview: skeleton loaders for KPI + chart; do not block Scan behind dashboard fetch.  
- Images (logo): sized variants; max height in top bar ~28–32px.  
- Prefer virtualized lists for long inventory on low-end tablets.

### 7.5 Orientation

- Portrait: default ops layout.  
- Landscape tablet: may use collapsed sidebar + two-column inventory detail.  
- Locking orientation is **not** allowed except optional Scan camera assist (user-dismissible).

### 7.6 PWA / install (optional Release 2)

- Responsive web is mandatory in Release 1.  
- Add-to-home-screen / offline scan queue may come later; do not block R1 UI on PWA.

---

## 8. Empty, loading, and error states

### 8.1 Empty state anatomy

1. Simple illustration or icon (monochrome, theme `muted`/`foreground`) — **no** stock photos  
2. Title (i18n)  
3. One sentence explanation  
4. Primary CTA (if user can fix) + optional secondary link  

Copy must use branding placeholders where needed (`{productName}`), never a fixed vendor name.

**Examples (English source; translate via catalogs):**

| Context | Title | Body | CTA |
|---------|-------|------|-----|
| No inventory in scope | No stock in this scope | Receive inbound or widen facility scope. | Go to Inbound |
| QC queue empty | Nothing pending QC | Cleared stock is available for departments. | View Inventory |
| No issues | No open consumption requests | Create an issue when a department needs stock. | Create issue |

### 8.2 Loading

- Skeletons matching final layout (KPI bones, table rows).  
- No layout jump when data arrives (reserve min-heights).  

### 8.3 Errors

- Inline for field errors; page-level banner for API failure.  
- Retry button when idempotent/safe.  
- Stable error `code` from API → client i18n string.

---

## 9. Module-specific UI notes

| Module | UI emphasis |
|--------|-------------|
| Scan | Max input focus; action buttons sticky; camera optional secondary |
| QC | Queue sorted by age; pass/fail confirm with reason on fail |
| Consumption | Allocation preview table before commit; shortage callout |
| Inbound / Transfers | Stepper or clear status timeline; scan shortcuts |
| Print | Preview + download; hide app chrome in `@media print` |
| Settings → Branding | Live preview panel; token editors; logo upload |

---

## 10. Build sequence (implementation order)

Realistic sequence after design sign-off—not a “premium dashboard only” vertical slice:

| Step | Deliverable | Exit criteria |
|------|-------------|---------------|
| 1 | Design tokens + ThemeProvider from bootstrap | White-label name/logo/colors apply |
| 2 | App shell: top bar, responsive sidebar/drawer, scope, locale | Works sm/md/lg; RTL smoke |
| 3 | Route stubs + empty states for all R1 modules | Nav complete; no dead ends |
| 4 | Overview KPIs + action queue (live API) | No hardcoded metrics |
| 5 | Chart wrapper + one trend chart (motion + reduced-motion) | Responsive resize OK |
| 6 | Inventory/QC/Inbound tables with mobile card fallback | Touch targets OK |
| 7 | Scan + consumption allocation UX | Journeys J1–J5 operable on tablet |
| 8 | Print CSS + settings branding editor | Label preview branded |
| 9 | A11y pass + visual QA checklist (§11) | AA on core flows |

**Honest outcome:** A **credible, operable, white-label WMS console**—not a marketing SaaS landing clone. Premium feel comes from hierarchy, contrast, motion restraint, and mobile fitness—not from fake metrics or locked purple themes.

---

## 11. Acceptance checklist (UI)

### Cross-cutting

- [ ] No hardcoded product name/logo/brand colors in components  
- [ ] Theme tokens drive chrome + charts  
- [ ] EN/HI/AR strings; Arabic RTL does not clip sidebar or tables  
- [ ] Focus visible; keyboard reaches all primary actions  
- [ ] `prefers-reduced-motion` disables chart entrance animation  

### Responsive

- [ ] `sm`: drawer nav; tables degrade to cards/priority columns  
- [ ] `md`/`lg`: usable tablet portrait & landscape for Scan + QC  
- [ ] Touch targets ≥ 44px on Scan, QC pass/fail, primary CTAs  
- [ ] Safe-area padding on iOS/Android browsers  
- [ ] Overview readable without horizontal page scroll  

### Dashboard

- [ ] ≤ 4 KPIs; Pending QC visually distinct from Available  
- [ ] Charts resize with container; empty/error states intentional  
- [ ] Action queue links to real modules  

### Sidebar

- [ ] Expand/collapse ≤ 200ms; preference persisted on desktop  
- [ ] Mobile drawer with focus trap and Esc  

---

## 12. Document control

| Version | Date | Notes |
|---------|------|-------|
| 1.0 | 2026-10-05 | Replaced prompt-draft with product UI standard + mobile/tablet |

Index this file from [Frontend UX](../design/08-frontend-ux.md) as the detailed visual/responsive standard.
