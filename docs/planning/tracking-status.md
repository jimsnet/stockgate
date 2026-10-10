# Tracking status

**Last updated:** 2026-10-10  
**Current phase:** Phase 2 — Release 1 (domain and web screens done, Insights, orders and approval/QC e-mails added; the release tasks remain, see §3.1)  
**Overall:** 🟢 Design signed off · Phase 1 (Foundation) authorized 2026-10-05

Update this file when task status changes. Task definitions live in [tasks-list.md](tasks-list.md).

---

## 1. Phase rollup

| Phase | Status | % | Notes |
|-------|--------|---|-------|
| Phase 0 Planning | In progress | 75% | All decisions settled; checklist sign-off left |
| Phase 1 Foundation | Done | ~100% | Remaining: web telemetry (Node) and a log backend, not in R1 scope |
| Phase 2 Release 1 | In progress | — | Done: P2-C01–C05, inventory P2-D01–D07 (API), workflows P2-F01–F04 (API: receipts, QC inspections, stock issues, transfers + routes), workflow tenant settings, QR resolve/labels/print audit (P2-Q01/Q02), web screens for inventory, workflows, scan (camera + offline queue) and label printing, top-bar facility selection, theme library with per-user choice, suppliers with label formats and duplicate-code check (P2-Q03a), demo data scripts; recipes, wastage, traceability, code numbering, sortable and filterable tables, Insights dashboards (2026-10-07/08). Open: see §3.1 |
| Phase 3 Release 2 | Deferred | 0% | Helm still R2 unless pulled later |

---

## 2. Milestone status

| Milestone | Status | Target date | Actual |
|-----------|--------|-------------|--------|
| M0 Planning closed | In progress | After checklist sign-off | — |
| M1 Authenticated shell | Done | 2026-10-06 | 2026-10-06 (sign-in through Keycloak, branded shell, role-aware navigation, en/hi/ar incl. RTL) |
| M2 Receive → QC → Available | In progress | _TBD_ | Receive, post and QC decisions verified in the browser 2026-10-06 |
| M3 Consume + Transfer + Scan + offline | In progress | _TBD_ | Screens, scan task mode and offline queue built; consume/transfer verified end to end in the browser 2026-10-06 |
| M4 R1 RC | Todo | _TBD_ | — |
| M5 R1 GA `1.0.0` | Todo | _TBD_ | — |

---

## 3. Task board (active focus)

### Phase 0

| ID | Status | Owner | Notes |
|----|--------|-------|-------|
| P0-01 | Done | Owner | All Q1–Q23 answered |
| P0-02 | In progress | Agent | Decisions doc + log updated |
| P0-03 | Done | Owner | Signed off 2026-10-05 ("if no other gaps exist"); final gap pass done: API doc + journeys J1/J6 aligned to Q8 = C′ |
| P0-04 | In progress | Agent | R1 freeze draft below |
| P0-05 | Done (Q8) | Agent | [ADR-012](../adr/012-pack-container-and-expiry-tracking.md) written. Q4 (department) is a small scope item, covered in decisions doc |
| P0-06 | Done | Owner | Phase 1 authorized 2026-10-05. Standing instruction: during implementation, raise any gap as a question |

### R1 scope freeze (draft)

**In:** Single-tenant multi-warehouse; QC gate; block+suffix QR; camera scan; offline scan queue; full EN/HI/AR; Compose local+server; Keycloak; OpenBao volume; single-node Kafka; one Postgres multi-schema; Poetry; GHA; images as `release/images/*.tar.gz`; hosts localhost + stockgate.flagestrator.com; seed Stockgate/Flagestrator.  
**Out (R2 unless changed):** Helm/K8s, remote registry, multi-tenant SaaS, ZPL printers (PDF/PNG OK).  
**Added 2026-10-09 (orders):** purchase orders, supplier bills with three-way match, payments made and received, customer orders (from stock or made to order), dispatch, sales invoices with GST, exports, e-invoice and e-way bill (switched off until configured). Credit notes stay R2. See [decisions-2026-10-09-orders.md](decisions-2026-10-09-orders.md).

### 3.1 Remaining for R1 (review of 2026-10-08)

Suggested order: the release tasks.

| ID | Item | Kind | Status | Notes |
|----|------|------|--------|-------|
| R1-01 | Approval and QC e-mails (P2-F06) | Feature | Done (2026-10-10) | Workflow queues `notification.notify`; notification finds the people in Keycloak (client `wms-notification`, `view-users` only, secret in OpenBao) by role, tenant and facility, and mails each in their language. Sent: waiting for approval (supervisors, tenant admins; not the author unless self-approval), stock waiting for QC (inspectors, supervisors), outcome to the author (approved, rejected, cancelled by someone else), QC rejection to whoever received the stock. Each kind can be switched off in Workflow settings. Live check: issue approval and cancellation mails in Mailpit; the QC mails are covered by tests only |
| R1-02 | Stock correction screen | Feature | Done (2026-10-08) | Stock corrections (`SC-…`): an operator counts stock (from the inventory row or by search), picks a reason, and sends it for approval; a supervisor or admin approves (not their own) or rejects with a note. Inventory applies the difference and refuses it with `STOCK_CHANGED` if stock moved since the count, and the author then recounts. Full cycle counts stay R2 (P3-01) |
| R1-03 | Facility or store deactivation checks stock | Gap | Done (2026-10-10) | Inventory announces each position's occupancy (`inventory.position_changed`, stock items and in-transit arrivals); catalog keeps a copy (`catalog.stock_positions`) and refuses deactivation with `FACILITY_HOLDS_STOCK` (whole subtree) or `STORE_HOLDS_STOCK` |
| R1-04 | Unit and expiry-group expiry in the receipt form | Gap | Done (2026-10-10) | Receipt lines take expiry groups (quantity and expiry each) for `expiry_group` SKUs and one expiry per unit (up to 200) for SKUs serialized at receipt; the detail view lists them |
| R1-05 | Names instead of user IDs | Gap | Done (2026-10-10) | Workflow records the name of everyone who writes a document (`workflow.people`) and serves `GET /people?id=…`; receipts, QC, issues, transfers and corrections show "by <name>". Documents written before this show a short ID until that person acts again |
| R1-06 | Facility and store codes beyond the first 200 | Gap | Done (2026-10-10) | Catalog lists take repeated `id=` filters; the web pages through all active facilities and stores and looks up any code still missing (inactive ones) by ID |
| R1-07 | "Resend catalog" admin action | Gap | Done (2026-10-10) | Administration > Maintenance > Resend catalog (`POST /api/catalog/v1/admin/resend`) re-announces every catalog record; copies accept a resend of the version they already hold |
| R1-08 | Clean-up of orphaned branding images | Gap | Done (2026-10-10) | An upload whose save fails deletes its image; an hourly platform sweeper removes images no tenant references (older than ten minutes) |
| R1-09 | Commerce service, customers and tax engine | Feature | Done (2026-10-09) | New `svc-commerce` (schema `commerce`, `/api/commerce/v1`, outbox and inbox, catalog copy, numbering), roles `purchasing`, `sales`, `accounts`, Orders menu. Customers master; tax and address fields on suppliers, SKUs and facilities; tenant country and base currency; data-driven tax engine seeded with India GST; Administration > Tax |
| R1-10 | Purchase orders | Feature | Done (2026-10-09) | `PO-…` with approval above a threshold, print; receipts name PO lines (over-receipt tolerance); received, accepted and rejected quantities from receipt and QC events |
| R1-11 | Supplier bills and payments made | Feature | Done (2026-10-09) | `BILL-…` with three-way match and approved exceptions; payments with allocation, on-account balance and ageing |
| R1-12 | Customer orders | Feature | Done (2026-10-09) | `SO-…` with price, tax and credit check; `from_stock` lines reserved, `make` lines raise production issues from the recipe (output linked back, sub-assembly shortages listed) |
| R1-13 | Dispatch | Feature | Done (2026-10-09) | Delivery note `DN-…` in workflow, new inventory `dispatch` kind (QC-passed stock only), pick by scan, print |
| R1-14 | Sales invoices, payments received and exports | Feature | Done (2026-10-09) | `INV/<fy>/<n>` per facility from posted dispatches, place-of-supply tax, print with amount in words, payments received, CSV and GSTR-1-style exports |
| R1-15 | GST e-invoice and e-way bill | Feature | Done (2026-10-09) | Off until an admin configures a GSTIN (Administration > Integrations); credentials only in OpenBao. Off: IRP JSON download and IRN / e-way bill entered by hand. On: outbox command, commerce consumer, NIC IRP or GSP, delivery log, dead letter. Real portal calls not yet tried (needs sandbox credentials) |
| P2-T02 | E2E Playwright J1–J7 | Release | Todo | No Playwright set-up yet; every journey so far checked by hand in the browser |
| P2-T04 | Telemetry on/off verification | Release | Todo | Verified by hand in P1-I05; not recorded as a test |
| P2-T05 | R1 acceptance checklist on staging | Release | Todo | Needs a staging host |
| P2-T06 | Backup and restore runbook drill | Release | Todo | No runbook yet |
| P2-T07 | Tag `1.0.0-rc` / `1.0.0` + changelog | Release | Todo | No changelog yet |
| P1-Q01 | First CI run | Release | Blocked (B5) | Workflow written, never run |

---

## 4. Blockers

| ID | Blocker | Since | Resolution needed |
|----|---------|-------|-------------------|
| B1 | ~~Q8 unanswered~~ | 2026-10-05 | **Resolved: C′** |
| B2 | ~~Design sign-off checklist unchecked~~ | 2026-10-05 | **Resolved:** P0-03 signed off 2026-10-05 |
| B3 | ~~Phase 1 not authorized (by policy Q20)~~ | 2026-10-05 | **Resolved:** P0-06 authorized 2026-10-05 |
| B4 | R1 scope freeze (P0-04) still a draft | 2026-10-05 | Owner confirms §3 "R1 scope freeze", including the additions since (recipes, wastage, traceability, Insights). **Lifted for orders (2026-10-09):** the owner added orders, invoicing and tax to R1 (R1-09 to R1-15); the rest of the freeze still needs confirming |
| B5 | CI workflow never run (no git remote) | 2026-10-06 | Owner provides a remote; first run may need runner fixes |

---

## 5. Decisions log

| Q# | Topic | Answer | Date | Decided by |
|----|-------|--------|------|------------|
| Q1 | Design sign-off owner / date | Owner (you), after gap analysis | 2026-10-05 | Owner |
| Q2 | R1 deploy target | Server Docker + Docker Desktop; `localhost` + `stockgate.flagestrator.com` | 2026-10-05 | Owner |
| Q3 | Tenancy | Single tenant, multi-warehouse/locations | 2026-10-05 | Owner |
| Q4 | Department / cost object | **D** — Department master + optional WO/reference note | 2026-10-05 | Owner |
| Q5 | QC fail disposition | Both quarantine and return (operator chooses) | 2026-10-05 | Owner |
| Q6 | Issue approval | Tenant setting | 2026-10-05 | Owner |
| Q7 | Re-QC on transfer | Default **off** | 2026-10-05 | Owner |
| Q8 | Pack handling with mixed expiry | **C′ — by SKU:** `serialized_item` → per-unit QR + expiry; `expiry_group` → expiry groups, consume by qty via FEFO; pack is a container with no single expiry | 2026-10-05 | Owner |
| Q8b | Supplier QR format | Varies per supplier → per-supplier QR profile (`opaque`/`url_template`/`gs1`/`regex`); parsed data pre-fills only | 2026-10-05 | Owner |
| Q8c | Supplier QR uniqueness | Unique per pack → `UNIQUE (tenant, supplier, code)`; re-receive blocked (supervisor override) | 2026-10-05 | Owner |
| Q9 | i18n depth | Full EN+HI+AR | 2026-10-05 | Owner |
| Q10 | Branding seed | Company Flagestrator; product Stockgate | 2026-10-05 | Owner |
| Q11 | Monorepo tooling | **A** — Poetry + pnpm + Makefile/just | 2026-10-05 | Owner |
| Q12 | Python packaging | Poetry | 2026-10-05 | Owner |
| Q13 | Postgres layout | One instance, multiple schemas | 2026-10-05 | Owner |
| Q14 | Keycloak | In Compose for all envs | 2026-10-05 | Owner |
| Q15 | OpenBao | Mounted volume for data + seal/init/root material (not in git) | 2026-10-05 | Owner |
| Q16 | Kafka | Single-node OK | 2026-10-05 | Owner |
| Q17 | CI | GitHub Actions | 2026-10-05 | Owner |
| Q18 | Images | `release/images/*.tar.gz` local store | 2026-10-05 | Owner |
| Q19 | Capacity | Recommended: single primary stream, phased gates | 2026-10-05 | Owner accepted rec |
| Q20 | Start coding | Wait for checklist sign-off | 2026-10-05 | Owner |
| Q21 | Devices | Desktop + tablet | 2026-10-05 | Owner |
| Q22 | Camera R1 | Must-have | 2026-10-05 | Owner |
| Q23 | Offline scan R1 | Yes | 2026-10-05 | Owner |
| Q27 | OpenBao unseal custody (R1, single host) | Keep shares in the host key file with automatic unseal; operator backs them up offline; revisit before multi-site | 2026-10-06 | Owner |

| O1–O20 | Orders, invoicing and tax | Separate `svc-commerce`; data-driven tax engine (India GST seed); invoice series per facility and financial year; e-invoice and e-way bill built but off until configured, credentials only in OpenBao; credit notes R2 | 2026-10-09 | Owner (plan) |

Detail + open options: [decisions-2026-10-05.md](decisions-2026-10-05.md); orders: [decisions-2026-10-09-orders.md](decisions-2026-10-09-orders.md).

---

## 6. Risk radar

| Risk | Level | Status |
|------|-------|--------|
| Offline scan + camera in R1 increases scope | High | Accepted into R1 — plan capacity |
| QC/pack edge cases (partial QC, mixed expiry) | Medium | Mitigated: Q8 = C′ decided; needs property tests |
| Local tar.gz image distribution (no registry) | Medium | Document load/save scripts in release/ |
| OpenBao keys on volume | High (ops) | Backup/permissions runbook required |
| i18n full three languages | Medium | Accepted; CI key parity from P1 |

---

## 7. Weekly notes

### 2026-10-10 (approval and QC e-mails, R1-01)

- **R1-01:** workflow decides when an e-mail is due (issue, correction or transfer waiting for approval; stock waiting for QC; outcome to the author; QC rejection to the receiver) and queues `notification.notify` with an audience by role or user and facility. Notification finds the people in Keycloak through the read-only `wms-notification` client (`view-users`; secret `WMS_NOTIFICATION_CLIENT_SECRET` in `.env`, seeded into OpenBao `oidc/notification`), caches them 60 s per tenant, and sends one mail per person in their language with a link under `APP_PUBLIC_URL`. A command that finds nobody is logged as `skipped`. Workflow settings has four e-mail switches (all on). Tests: notification 51, workflow 76, web 277. Existing installs: add `WMS_NOTIFICATION_CLIENT_SECRET` to `.env` and rerun `openbao-init` and `keycloak-config`.

### 2026-10-10 (gaps R1-03 to R1-08 closed)

- **R1-03:** a facility (with everything under it) or store that holds stock, or expects stock in transit, can no longer be deactivated. Inventory sends `inventory.position_changed` after every posting (a migration announced the existing state); catalog keeps the latest per position.
- **R1-04:** the receipt form has an "Expiry by group" or "Expiry per unit" section, depending on how the item is tracked.
- **R1-05:** workflow documents show who created, approved, rejected or decided them by name. Names come from `workflow.people`, filled whenever someone writes a workflow document.
- **R1-06:** facility and store codes resolve for any number of records, inactive ones included.
- **R1-07:** Administration > Maintenance > Resend catalog. The replica rule now accepts the same version again (`version <= EXCLUDED.version`), so a resend repairs copies that drifted.
- **R1-08:** orphaned branding images are cleaned up (immediately when the save fails, otherwise by the hourly sweeper). The shared object-store client gained listing (ListObjectsV2).
- Left in §3.1: R1-01 (approval and QC e-mails) and the release tasks.

### 2026-10-09 (orders, invoicing and tax: R1-09 to R1-15)

- **Scope:** orders added to R1 (B4 lifted for orders); decisions O1–O20 in [decisions-2026-10-09-orders.md](decisions-2026-10-09-orders.md); design in 04-domain-model §2.6 and §3.7–3.9 and 06-api-design §6c.
- **New service `svc-commerce`** (28347a3, 24ddc37): schema `commerce`, gateway route, topics `wms.commerce.events` and `wms.commerce.commands`, `migrate-commerce`; roles `purchasing`, `sales`, `accounts`; Orders menu. Customers master; GSTIN, address and region on suppliers and facilities; tax category and HSN on SKUs; tenant country and base currency. Tax engine with dated rates and components, seeded with India GST; Administration > Tax.
- **Purchase to pay** (48e7773, 2111687): purchase orders with approval and print; receipts name PO lines and refuse over-receipt beyond the tolerance; QC results flow back as accepted and rejected quantities. Supplier bills match three ways (exceptions approved with a reason); payments made are allocated across bills, with ageing.
- **Order to cash** (2730008, f796086, eff4896): customer orders with credit check, reservation for stock lines and production issues for make lines; dispatch (`DN-…`) as a workflow document with a new inventory `dispatch` kind and pick by scan; sales invoices from dispatches (`INV/2627/00001`, per facility), payments received, CSV and GSTR-1-style exports.
- **E-invoice and e-way bill** (e899b83): Administration > Integrations per GSTIN (provider, mode, e-way threshold, Test connection, delivery log). Off by default: download the IRP JSON (it lists what is missing, e.g. HSN or PIN code), enter the IRN and the e-way bill by hand, record an IRN cancelled on the portal within 24 hours. On: a commerce consumer registers invoices and makes e-way bills from the IRN, with retries and a dead letter. Credentials only in OpenBao (`secret/wms/<env>/einvoice/<tenant>`).
- **Checked in the browser:** each step end to end as admin; Integrations refuses switching on without credentials; the invoice panel lists the IRP problems of the demo invoice.
- **Not done yet:** a run against the NIC sandbox (needs credentials); credit notes (R2).
- **Checks:** commerce 43 tests, web 269; ruff and mypy clean.

### 2026-10-08 (wastage, Insights, review of what is left)

- **Tables:** column filters open from a button in each header instead of a permanent filter row; status icons have solid, distinct colours.
- **Consumption wastage:** actual wastage is recorded per issued line and reported against the recipe's expected wastage (Consumption › Wastage).
- **Insights menu** (between Master data and Administration), each with a date range (30/90 days, 12 months or custom), day/week/month buckets, KPIs, trend charts and a sortable ranking:
  - **Suppliers** (workflow): receipts, items inspected and rejected, pass rate, rejection reasons, days between deliveries. QC decides per stock item (lot, pack or unit), so the figures say "items", not "lines".
  - **SKUs** (inventory): stock level, receipts, use, rejections, daily use and days of cover.
  - **Facilities** (inventory): held stock, QC backlog, expiry and movements, each facility rolling up everything inside it; drill down level by level with a breadcrumb.
  - **Production** (workflow): issued requests by the product the recipe makes; expected versus actual wastage per material line (rates, so units compare), materials wasted most above the recipe, planned and made quantities.
  - **QC inspectors** (workflow, supervisors and administrators only, enforced by the service): decisions, rejects, corrections, scanning share, waiting time, open backlog. Names come from the new `workflow.people` table (migration 0011), filled when someone decides; earlier decisions show a short user ID.
- **Fixed:** `test_wastage` compared against today's date while the test clock is fixed (it would have started failing).
- **Review:** what is still missing for R1 is listed in §3.1; blockers B2/B3 marked resolved (they were closed on 2026-10-05), B4/B5 added.
- **Checks:** workflow 48 tests, inventory 55, web 260. API rows for all Insights endpoints in 06-api-design.
- **Stock corrections (R1-02):** new document `SC-…` (workflow migration 0012, prefix in Numbering) under Stock movement, with a "Correct" button on each inventory row. Lines hold the system quantity counted against and the counted quantity. Approval follows the tenant's own-approval rule, and a rejection carries a note. Inventory adjustment lines accept `expected` and refuse with `STOCK_CHANGED` when stock moved since the count. Checked in the browser: supervisor counted 23 of 25, admin approved, holding now 23 with an `adjustment` transaction. Checks: workflow 53, inventory 56, web 262.

### 2026-10-07 (owner feedback: recipes, traceability, numbering, navigation)

- **Scan everywhere:** scan-driven inbound, QC, transfers and print; issues record what was consumed per stock item; Suppliers has its own menu; Items renamed "Products (SKUs)".
- **Products:** QR code per SKU in the list and a live preview in the form.
- **Recipes:** product types, active and inactive recipes with expected wastage per material; consumption requests raised from a product's recipe.
- **Inventory items:** manufacture date captured at receipt, batch or unit number, supplier batch and a QR code per item.
- **Consumption:** full location (warehouse, zone, rack, bin) of reserved and issued stock.
- **Traceability:** document numbers on stock, production output, batch trace forward and back; clickable rows and cross-links between tables.
- **Code numbering:** one configurable naming convention for document and stock codes (Operations settings › Numbering); receipts and QC show each code's outcome.
- **Navigation:** modules ordered by business workflow under section headings that fold and unfold (remembered per user); departments, store kinds and approvals moved to an Operations settings menu.
- **Tables, receipt form, scan, print:** sort and filter every column (server-side for lists), page size, status icons with a label on hover, a friendlier receipt form, ad-hoc scan look-up without choosing a document; row actions as icon buttons with tooltips; scrollbars follow the theme.

### 2026-10-06 (owner feedback: scanning everywhere, naming)

- **Navigation and naming:** Suppliers has its own menu item (`/app/suppliers`; the old Items → Suppliers address redirects). Items is now "Products (SKUs)" and the item code is "SKU" across the screens, en/hi/ar.
- **Product barcode (GTIN):** SKUs carry an optional `gtin` (8/12/13/14 digits, check digit verified, stored as 14, unique per tenant, `GTIN_TAKEN`); `GET /skus?gtin=` and `q` match it (catalog migration 0004).
- **Inbound:** "Scan to add lines" on the receipt: each supplier label (or a product QR) adds a line with the product found by the label's GTIN, the supplier code, batch, expiry and quantity; one code is one pack. Each line and the posted lines show whether the stock will wait as QC pending (product requires QC) or be ready at once; inventory already sets the status from the product.
- **Quality control:** the queue has "Find by scanning a code" (`GET /inspections?code=`): one open inspection with that stock opens directly, otherwise the list is filtered; the inspection page scans to find the line.
- **Consumption:** issues record what was actually consumed per stock item (workflow migration 0005, `workflow.issue_consumptions`, filled from `inventory.stock_consumed`) and the issue page shows product, batch/unit/expiry-group code, place, quantity, expiry and when. Issues fulfilled before this change have no rows.
- **Transfers:** "Scan to add a line" in the draft editor: a batch or unit adds that stock with its free quantity at the from place (and sets the from place when empty); a product QR adds a line to fill in; packs, duplicates and stock not at the from place are explained.
- **Scan page:** a "How to use this page" guide and, per task, which documents the document list shows (QC: open inspections; Pick: approved or partly issued issues; Add to transfer: draft transfers; Confirm arrival: transfers in transit).
- **Print:** add codes by scanning, by importing a CSV/text file (first column), or as a numbered series `base-1 … base-n` (the codes inventory gives units split from a pack); unknown codes can be removed in one click. Only codes the system knows can be printed.
- **Checks:** catalog 71 tests, workflow 33, web 236.

### 2026-10-06 (suppliers and their label formats, demo data)

- **P2-Q03a done:** supplier master in svc-catalog (`/api/catalog/v1/suppliers`, code, contacts, active/inactive) with a per-supplier label format: `opaque` (whole scan), `url_template` (`{code}`, `{lot}`, `{expiry}`), `gs1` (element strings in brackets or with FNC1, and Digital Link URLs; reads GTIN, serial, SSCC, lot, production date `(11)`, expiry `(17)`, count `(30)` and net quantity `(310n)`; GTIN/SSCC check digits verified; pack identity auto / SSCC / GTIN + serial / all values) and `regex` (named groups, RE2 so a pattern cannot hang the service). `POST /suppliers/{id}/parse` and `POST /suppliers/qr-profile/test` return the parsed facts, or `422 QR_NOT_MATCHED` with the reason.
- **Receipts require a supplier** (owner decision). A line can carry the supplier's code: one code is one pack (`UNIQUE (tenant, supplier, code)` in inventory). Receiving a code again is blocked with `DUPLICATE_SUPPLIER_CODE` unless the line has a reason; only supervisors and admins may give it (`OVERRIDE_NOT_ALLOWED` otherwise), and the receipt records who allowed it. svc-qr resolves supplier codes to the pack.
- **Web:** Items → Suppliers (list, editor with "Try a scan"); the receipt form has a required supplier, a label scan per line that fills code, batch, expiry and quantity, a warning when the code was received before (or appears twice in the receipt), and the override reason for supervisors. en/hi/ar.
- **Fixes found on the way:** inventory rejected a block size on `expiry_group` items (now the stock is split into packs of the block size, the last pack takes the rest, per 05-data-model); a saved receipt draft showed "unsaved changes" as soon as the item details loaded, and after a save the batch field disappeared until reload (so the next save could drop the batch).
- **Demo data:** `scripts/demo-data.ps1 [-Reset] [-Yes]` (dev/test only) empties the service schemas and Kafka topics, then `scripts/seed_demo.py` loads locations (Mumbai, Delhi, Pune), departments and stores, 20 items across every tracking mode and unit (litres, kg, metres, ml, rolls, boxes), seven suppliers covering every label format, and documents in every state: posted receipts read from real labels, passed and failed QC, an open inspection, a repeat code allowed by a supervisor, drafts, issues (fulfilled, approved, waiting) and transfers (received, in transit). Keycloak gets a public `wms-dev-cli` client for scripts (dev only).
- **Checks:** web 230 tests, catalog 69, inventory 45, workflow 33, qr 12; smoke passes; all eight images pass the protection check (the notification and worker `:dev` images on this machine were stale builds with source and were rebuilt).
- **Owner follow-ups (same day):** a label scanned before the supplier is chosen now finds the supplier (`POST /suppliers/identify`: one match sets the receipt's supplier and fills the line, several are offered as choices, none says so); demo users get a permanent password (no forced change at first sign-in, existing users cleared by `keycloak-seed`). Duplicate codes stay checked against received stock only, not other open drafts (owner: leave as is; the second draft to post is blocked). Checks: catalog 70 tests, web 232.
- **Known limits:** a GS1 label fits every GS1 supplier's format, so with several GS1 suppliers the receiver chooses among them.

### 2026-10-06 (gap answers, QR scan/print, web screens)

- **Gap answers (svc-workflow):** tenant settings `GET/PUT /api/workflow/v1/settings` — `require_issue_approval` (default on), `allow_self_approval` (default **off**: nobody approves their own issue or transfer), `qc_by_other_user` (default on: whoever received stock cannot inspect it), `reservation_hold_days` (default 0 = no expiry). Issues can be fulfilled in part (`only_picked`, `partially_fulfilled`), closed (remaining reservations released) and extended; a sweep releases expired reservations. Inspections: pass/fail remaining with an expected count, paged lines, decision audit, reason codes.
- **Scan actions (svc-workflow):** `POST /scan/qc|pick|transfer-add|transfer-confirm`, each requiring an `Idempotency-Key` (a retried scan acts once; the BFF forwards the key and `idempotent-replayed`).
- **svc-qr (P2-Q01/Q02):** code registry projected from catalog, inventory and workflow events; `GET /resolve?value=` (accepts `<scheme><target>/<code>` or a bare code) returns what a code is, where it is, its open documents and the actions the caller may take; `POST /labels` returns label data and records every print (a reprint needs a reason, `409 REPRINT_REASON_REQUIRED`); `GET /labels/prints` is the print audit. The tenant's QR scheme is on `GET /platform/v1/tenants/me` (`qr_uri_scheme`).
- **Web (P2 screens):** Overview (KPI cards and role-based work queues), Inventory (balances and stock rows with filters, expiry badges, select-to-print), Inbound, QC, Consumption, Transfers (+ Routes), Settings › Workflow, Scan (handheld wedge and camera — BarcodeDetector with a jsQR fallback; task mode for QC, pick, transfer add/confirm; offline queue in IndexedDB per user and tenant, replayed in order with the same idempotency keys) and Print (QR drawn as SVG in the browser, 38×25 / 50×30 / 100×50 mm and A4 3×8 sheet, prints once per prepared batch). en/hi/ar complete, RTL checked.
- **Verified live in the browser:** receipt created and posted through Kafka (pack codes listed with a print link), labels prepared, reprint refused without a reason and recorded with one, scan lookup of a pack, QC by scan refused for the user who received the stock and accepted for an inspector (one scan decided the pack's 10 lines), Arabic RTL.
- **Bugs found and fixed on the way:** the browser received only the `catalog`/`settings` messages (new screens showed raw keys; a test now checks every client namespace is sent); a line's quantity typed while its item details were loading was lost (regression test added); print history read a list endpoint as paged; a flaky session tamper test.
- **Consumption and transfer run end to end in the browser (2026-10-06):** QC fail with a reason then pass the rest; issue created, submitted, approved by a supervisor (reservation with hold date), picked by scan (bare code and `wms://` payload, duplicate pick refused), issued for the picked units only (`partially_fulfilled`), extended and closed short; transfer route chosen automatically, own approval refused, approved by another person, shipped, arrival confirmed by scan, received in two steps. Balances matched at every step.
- **Fixed after that run:** the QC fail dialog and scan messages showed raw quantities (`1.000000`) and the dialog pre-filled them so typing appended; the transfer-confirm message was ambiguous; a disabled Approve on your own transfer gave no reason (now a notice, as for issues); disabled buttons looked enabled (no disabled style at all); the Overview counted only issues awaiting approval (transfers now have a KPI and a queue, backed by `GET /transfers?awaiting_approval=true`). The workflow test helper silently dropped a query string written into the path; filters are now passed as parameters.
- **Fixed next (owner feedback):** equal-expiry stock is now allocated by receipt time, pack code, unit number (FEFO/FIFO and transfer picks; `P-000001-2` before `-10`); the issue's Picked column is shown only while the issue is active (afterwards picks are consumed, so it read 0); the facility picker looks up the name of a chosen facility after a reload.
- **Top bar:** a facility picker (one or more facilities, or all; each includes everything below it) kept in a cookie and applied to every list and the Overview (services accept repeated `facility_id`, up to 50); the language switcher is a globe button with the language code (EN/HI/AR) and a menu.
- **Themes:** themes are a library (built-in Light, Dark, High contrast, plus up to 50 saved per tenant; tokens only, no free CSS) managed under Settings › Themes (copy, edit with preview, delete, make default). Every user picks their own in the account menu. The theme is served as a separate stylesheet (`/bff/theme.css`) instead of an inline `<style>`, and the structural CSS is split by area into `src/styles/*.css`. Platform migration `0004` creates `platform.themes` and turns each tenant's current theme into a saved "Organisation theme" set as default.
- Tests: web 225 (vitest), platform 82, inventory 38, workflow 31; smoke passes, images pass the protection check.
- **Known limits:** facility and store codes in lists come from the first 200 of each (larger tenants see "…" for the rest); people are shown by id where a name is not in the document; receipt unit-level expiry and expiry groups are not editable in the form yet; camera scanning needs HTTPS (or localhost).
- **Open gap (for the owner):** supplier QR profiles (`opaque` / `url_template` / `gs1` / `regex`, Q8b) and the duplicate supplier-code check at receipt (Q8c, supervisor override) need a supplier master in the catalog, which does not exist yet (P2-Q03a).

### 2026-10-06 (workflows: receipts, QC, stock issues, transfers)

- **P2-F01–F04 done (API, svc-workflow), under `/api/workflow/v1`:** inbound receipts (`draft → posting → posted`), QC inspections opened automatically for stock that arrives pending (partial pass/fail per line, one `qc` transaction on completion), stock issues (`submit → approve` reserves FEFO/FIFO → `fulfill` consumes the reservations; cancelling an approved issue releases them), transfers along tenant transfer routes (route and kind chosen at creation, approval when the route asks for it, ship → in transit → receive, re-QC opens an inspection) with five template routes per tenant. Numbers `RC-`/`QC-`/`IS-`/`TR-000001`. Roles and facility scope as in 06-api-design §5. Every status change is published as `workflow.document_status_changed`.
- **Workflow and inventory talk only over Kafka (Q24):** workflow publishes `workflow.posting_requested` with one inventory transaction (key `wf:<document>:<action>:<attempt>`, actor = the user); inventory posts it in a savepoint and answers with the transaction's event, or with the new `inventory.posting_rejected`. Workflow applies an answer only when it carries the key the document waits for; a refusal returns the document to its previous status with `last_error` (no `failed` status). Architecture, domain, data model, API and topic docs updated.
- **Inventory additions:** `transfer_out` / `transfer_in` kinds, `inventory.transit` table (migration 0003), `GET /transit`, events `inventory.transfer_shipped` / `inventory.transfer_received`, up to 10 000 lines per transaction (one per unit), and the consumer of posting requests. Shared library: `wms_common.consumers` (runs a service's consumers) and `wms_common.replica` (catalog copy handlers), now used by inventory and workflow.
- Tests: workflow 20 (real Postgres; inventory's answers fed through the real handlers: posting, rejection and retry, late answers ignored, inspections, issues, transfers, route matching and approvals, scopes), inventory 37, wms-common 72. Smoke now proves a live Kafka round trip (a transfer shipping more than exists comes back to draft with inventory's refusal code). Both images pass the protection check.
- **Gaps (for the owner):**
  1. Every stock issue needs a supervisor's approval; there is no tenant setting to skip it, and no self-approval rule (a supervisor may approve their own issue or transfer).
  2. Issues are fulfilled in one go (no partial fulfilment or back-orders); reservations made on approval still never expire.
  3. A document that refers to a SKU, facility or store created a moment ago may be refused with `*_NOT_FOUND` until workflow's catalog copy catches up; the user retries.
  4. An inspection has one line per stock item, so a serialized receipt of 1 000 units means 1 000 lines to decide (decisions can be sent in bulk; a "pass all" shortcut is not there yet).
  5. Workflow documents have no web screens yet, and no QR scan actions (P2-Q*).

### 2026-10-06 (inventory: ledger, packs, QC, FEFO/FIFO, reservations)

- **P2-D01–D07 done (API, svc-inventory):** local copy of catalog SKUs, units, facilities and stores filled from `wms.catalog.events` (inbox-backed consumer, newer `version` wins; the topic is now compacted so a new consumer rebuilds the whole copy). Stock model per ADR-004/ADR-012: lots, packs with expiry groups or serial units, holdings per position and QC state, the `balances` view (`on_hand`, `pending_qc`, `qc_failed`, `reserved`, `expired`, `available`), append-only ledger. One command API `POST /transactions` with kinds `receipt`, `qc`, `consumption`, `adjustment`, `serialize`, `reserve`, `release`: atomic, idempotent (replay returns the stored result), per-SKU advisory locks, unit precision checked. Reads: `/balances`, `/stock`, `/packs`, `/packs/{id}`, `/ledger`, `/reservations`, `/transactions/{id}`, `POST /allocations/preview` (FEFO/FIFO), all limited to the caller's facility scope. One outbox event per transaction on `wms.inventory.events`.
- **P2-D07 scope note:** the inventory side is done (pack base codes, units `{base}-1…-N` at receipt, and a `serialize` transaction that explodes a pack later). Minting the matching QR identities belongs to svc-qr and is done with P2-Q01, which uses these codes as label values.
- Tests: inventory 31 (real Postgres: every receipt shape, QC of item and pack, FEFO/FIFO order, subtree and scope filters, reservations, expiry, serialize-on-demand, adjustments, idempotency, role checks). Smoke now checks inventory reads, that a bad receipt posts nothing and that a catalog SKU is known to inventory. The image passes the protection check.
- **Infra fix found on the way:** Kafka kept its data in `/tmp` inside the container instead of the `kafka-data` volume, so every re-create lost all topics and messages (the catalog events of earlier sessions were gone). `KAFKA_LOG_DIRS` now points at the volume. The dev stack's catalog events were published again to fill the inventory copy.
- **Owner defaults applied (questionnaire was cancelled; change any of them):** pack codes are tenant-wide `P-000123` (units `P-000123-1`, groups `P-000123-G1`); expired stock stays on hand but is never allocatable, reservable or consumable; a missing expiry defaults to receipt date + SKU shelf life; a missing lot code is generated as `L-YYYYMMDD-NNN`.
- **Open gaps (for the owner):**
  1. ~~Postings come only from the service account until the workflow documents exist~~ closed by P2-F01–F04 (see the next note); there is no inventory UI yet.
  2. Supplier QR / supplier lot code on a pack, and duplicate-scan protection, come with P2-Q03a. QR identities for packs and units (svc-qr registry, resolve) come with P2-Q01; inventory codes are already the values those labels will carry.
  3. Reservations do not expire; nothing sweeps stale ones yet.
  4. ~~In-transit stock and transfers come with P2-F04~~ closed: `transfer_out` / `transfer_in` and `inventory.transit`.
  5. Deactivating a facility or store in the catalog does not yet check whether stock is still there.
  6. A catalog record published before an inventory copy existed is only recovered because the topic is compacted; there is no "resend catalog" admin action yet.

### 2026-10-06 (Settings UI: branding, language and time zone)

- **P2-C04 done (branding + locale):** Settings gets two tabs (admins only edit). **Branding:** product/company name and support URL; logo and favicon upload/replace/remove (2 MiB checked before sending); the whole theme (11 colours with native picker, corner radii, base size, light/dark, font stacks) with a live preview, invalid values blocked and Discard. **Language and time zone:** tenant default language and IANA time zone with a live "now in this zone" sample; unknown zones cannot be saved. Every save sends the record version; the page and the shell refresh at once.
- Platform bootstrap now returns `default_timezone`; the web uses it as the date/time zone for formatting (removes the old "timeZone is UTC" limit). The BFF forgets its cached bootstrap after a successful branding change, so the change shows on the next page; other web replicas catch up within the 30 s cache time.
- Tests: web 201 (incl. two theme saves in a row, upload errors translated, cache clear only after a successful branding write), platform 78. Browser-checked end to end (browser → BFF → platform → SeaweedFS): logo/favicon upload, immutable sandboxed image URL, theme applied to the whole shell, time zone change, Arabic (RTL). Dev data restored afterwards.
- Facilities part of P2-C04 was delivered with P2-C01/P2-C05 (Facilities → Locations · Stores).
- **For the owner:** the QR prefix is shown read-only; time zone is a tenant default only (facility time zones from P2-C01 are not yet used for display).

### 2026-10-06 (branding API and logo upload)

- **P2-C03 done (API):** `PATCH /branding` (names, support URL, whole theme, default language and time zone; `version` + optional `If-Match`; `platform.branding_updated` event), `PUT|DELETE /branding/assets/{logo|favicon}` (raw image body; PNG/JPEG/WebP, favicon also ICO; max 2 MiB; re-encoded to PNG with Pillow, which drops metadata and appended payloads; SVG refused), and the public `GET /assets/<kind>-<hash>.png` (content-addressed, cached for a year, sandboxed). Storage: SeaweedFS bucket `wms-branding` through a small S3 client in `wms_common.objectstore` (SigV4 checked against the AWS test vector and live SeaweedFS), configuration from OpenBao `wms/<env>/s3`; without it uploads answer `503` and everything else keeps working. Migration `0003` adds `version` and `updated_by`. The PATCH/ETag helpers moved from the catalog into `wms_common.patching` for reuse.
- Tests: platform 78 (real Postgres + in-memory object store, incl. image edge cases), wms-common 72 (+1 live S3, skipped without credentials), catalog 39. Smoke checks the asset route and that a service account cannot change branding. The rebuilt image passes the protection check and Pillow works in the compiled build.
- **For the owner:** (1) `qr_uri_scheme` is not editable after provisioning, because changing it would make printed labels unreadable unless svc-qr keeps a legacy-prefix list; (2) SVG logos are refused (security and label printing); (3) default language and time zone are edited through the branding API although they live on the tenant record.
- **Known limits:** if the database write fails after the image was stored, the unreferenced object stays in the bucket (no clean-up job yet); an upload is checked end to end in the browser with the Settings UI (P2-C04).

### 2026-10-06 (catalog: facilities, stores, items)

- **P2-C01 done (facilities + tree):** `svc-catalog` facilities with types site/warehouse/zone/rack/bin (child deeper than parent, levels may be skipped), dotted `path` used for token facility scopes, optional IANA time zone; move/retype re-paths the subtree under a per-tenant advisory lock; deactivate bottom-up; reads filtered by the caller's scopes. Web: Facilities → Locations tree (add inside, edit/move, activate/deactivate, search, show inactive).
- **P2-C05 done (stores):** store kinds (tenant vocabulary with `default_allocatable`), departments, stores with optional department, `allocatable`, exactly one active+allocatable default store. Every tenant gets 5 kinds, 10 units and store `MAIN` on first use. Web: Facilities → Stores; Settings → Units of measure, Departments, Store kinds.
- **P2-C02 done (SKU + UoM + QC/QR policy fields):** units (immutable code and decimals), items with tracking mode, `serialize_on`, default block size, shelf life, `requires_qc` (default on), `re_qc_on_transfer` (default off). Web: new **Items** module (after Inventory).
- Common: ETag/`If-Match` optimistic concurrency, `catalog.*_created|updated` events with full state on `wms.catalog.events`, stable error codes translated in en/hi/ar. Tests: catalog 38 (real Postgres), web 188; smoke checks the default store, units, tree and that a service account cannot write. Browser-checked in English and Arabic (RTL) on tablet width.
- **Fixed on the way:** (1) `wms_common` request sessions now commit before the response is sent (FastAPI dependency `scope="function"`); before, a client could read stale data right after a successful write. (2) The compiled catalog image crashed at start because of a PEP 695 generic class; rule added to ADR-017. (3) Web: form dialogs kept red "invalid" borders when reopened; saved/error banners kept the old language after a language switch.
- **Owner decisions (2026-10-06):** item writes stay with admins + supervisors; If-Match stays optional (the web app always sends it); built-in store kinds, units and the `MAIN` store are shown translated while they keep their seeded name, a renamed record shows as typed (tests on both sides keep `defaults.py` and the web copy in sync).
- **Known limits:** facility deactivation does not check stock yet (comes with inventory, P2-D*); the facility scope switcher in the header is still not wired.

### 2026-10-06 (worker: outbox relay)

- **P1-S07 worker done:** `services/worker` relays every service outbox to Kafka (idempotent `acks=all` producer; strictly ordered per schema with an advisory lock, so several instances are safe; at-least-once; broker outages retried with backoff without burning attempts; permanently rejected messages dead-lettered to `wms.dead-letter` after 8 attempts; published rows purged after 7 days; `/readyz` fails when the loop stalls, Kafka rejects, or the oldest pending event is older than 5 min). 10 tests against a real Postgres; smoke now publishes a row through Postgres to Kafka and checks the `event_id` header. Dockerfile tolerates services without Alembic files.  
- P1-S08 (OpenAPI per service) was already satisfied by the generated services (`/api/<svc>/v1/openapi.json`, asserted in tests and smoke).  
- **P1-S10 done (Mailpit test notification path):** `wms_common.consumer` (idempotent inbox, retry, dead-letter, runner) and `wms_common.kafka` (shared producer/consumer wrappers, optional `kafka` extra) are reusable by the transfer events (P2-F04). `svc-notification` consumes `wms.notification.commands`, renders en/hi/ar templates, sends over SMTP (credentials from OpenBao), logs deliveries; `POST /test-email` and `GET /deliveries` (tenant_admin). Tests: wms-common 68, notification 24, worker 10; smoke now proves outbox -> worker -> Kafka -> consumer -> Mailpit and the delivery log. Known limits: e-mail text uses `PRODUCT_NAME` (tenant branding in templates comes with the notification templates work); an e-mail can repeat after a crash between SMTP and commit (at-least-once).
- **P1-Q01, Q02, Q04 done (CI + image distribution):** `.github/workflows/ci.yml` runs format, lint, strict types and tests for wms-common, six services and the worker (each against a Postgres 16 service), the web app (lint, types, tests, build), `docker compose config` validation of the base, dev and prod stacks, and builds all 8 images with a Trivy gate (fixed HIGH/CRITICAL fails the build). `scripts/check.sh` now uses `poetry run` so it works outside the tools container. `scripts/release-images.ps1 -Version x.y.z` builds and saves `release/images/<image>-<version>.tar.gz` plus `SHA256SUMS` (`-IncludeInfra` bundles third-party images for air-gapped servers); `scripts/load-images.sh` verifies checksums then `docker load`. Verified locally: 8 images saved (80-105 MB each), checksums and gzip integrity OK. The workflow itself has not run yet (no remote); the first run may show runner-specific issues. Also removed stray empty `infra/` and `data/` folders from the repo root.
- **P1-I04, P1-Q05 done (production overlay + env samples):** `docker-compose.prod.yml`: a `preflight` job blocks start on dev defaults, placeholder or short secrets, non-https URLs, missing TLS files and weak OpenBao key settings; the gateway is the only published service (443 TLS 1.2+ with HSTS, 80 redirects); Keycloak in production mode; app containers read-only, non-root, no capabilities, memory limits; capped logs; OpenBao audit to stdout; Mailpit behind a profile. `scripts/init-env.sh|ps1 prod --host <name>` writes `.env` from `infra/env/prod.env.example` with generated secrets; `scripts/tls-selfsigned.sh|ps1` makes test certificates; runbook `release/runbooks/deploy-prod.md`. Third-party images pinned (SeaweedFS 4.48, Mailpit v1.31.4, aws-cli 2.37.9). Verified by running the whole stack in production mode on https://localhost (self-signed): all services healthy, `smoke.ps1 -Prod` passes (TLS, redirect, HSTS, only 80/443 published, Keycloak admin not routed, outbox relay), and the dev stack still passes the normal smoke. **Gap found and fixed:** the realm import hardcoded the redirect URIs (localhost and stockgate), so any other host failed with `Invalid parameter: redirect_uri`; a new `keycloak-config` job sets them from `PUBLIC_ORIGINS` on every start. **Open decision:** OpenBao unseal shares are all stored in one file on the host and used for automatic unseal; real key custody (offline shares with manual unseal, or KMS auto-unseal) is not decided.
- **P1-I05 done (observability profile):** `--profile obs` adds the OpenTelemetry Collector (drops authorization/cookie attributes), Tempo, Prometheus and Grafana with provisioned data sources; services export when `TELEMETRY_ENABLED=true`. Verified end to end: HTTP request metrics reach Prometheus, traces (including `db.system=postgresql` spans) are searchable in Tempo through Grafana; with telemetry off nothing is imported or sent. **Fixed on the way:** the OpenTelemetry SQLAlchemy instrumentation does not support SQLAlchemy 2.1, so database spans were silently missing and an ERROR was logged at startup; wms-common now pins `sqlalchemy <2.1`, and all eight lock files were regenerated (this also brings the services' locks in line with the wms-common `kafka` extra). All Python checks (wms-common 68, platform 53, notification 24, worker 10, others 6 each) and web (176) pass. Phase 1 infrastructure and quality tasks are now complete except the web telemetry (Node) and a log backend, which are not in R1 scope.
- **Owner requirement: no readable or extractable code in released images ([ADR-017](../adr/017-no-readable-code-in-images.md)), done.** Python services, worker and `wms-common` are compiled to native extension modules (Nuitka) and their `.py` files deleted; Alembic migrations ship as bytecode only (`sourceless`); pip, Poetry, compilers and package managers are not in the runtime images; the web image has minified server bundles, no source maps, no TypeScript, no `npm`. The Dockerfiles fail the build when readable source remains, `scripts/verify-image-protection.*` inspects the finished images (all 8 pass), CI runs it per image, and `release-images.ps1` refuses to save a failing image. Verified on the running stack: migrations, seed job, all services, worker, e-mail path and the production smoke checks pass; telemetry (traces with database spans, HTTP metrics) works with compiled code. Changes needed: the seed job is now `python -c "from wms_platform.seed import run; run()"` because compiled modules cannot be started with `-m`. **Limits stated in the ADR:** compiled code is hard but not impossible to reverse; string constants stay visible; browser JavaScript cannot be hidden and the web server code is minified, not obfuscated; root on the host can still inspect memory. Production stack traces no longer show source lines.

### 2026-10-06 (login page, transfer model)

- **Login:** branded Keycloak login theme `wms` ([ADR-016](../adr/016-branded-keycloak-login-theme.md)): same look as the app, tenant brand and colours from the public bootstrap, en/hi/ar with RTL, applies to sign-in, reset/update password, OTP and required actions. `/login` forwards straight to it unless there is an error or sign-out notice. Smoke: +2 checks. Existing realm updated with `kcadm`; fresh installs via realm JSON.  
- **Transfers (owner clarification):** transfers cover rack-to-rack moves in one warehouse, custody hand-over between departments/stores (storehouse, production-store, production-floor, stockyard, archive) and combinations. Decided: separate tenant-configurable **Store** entity, stock keyed by (location, store); tenant-configurable **transfer routes** (no hard-coded source/destination); **always two-step** ship/receive, with workflow and inventory cooperating through Kafka events; **archive** = non-allocatable store, reversible by supervisor with reason. Docs updated (domain, data model, API, vision, tasks P2-C05/P2-F04, topics); web copy updated in en/hi/ar.

### 2026-10-06 (web app)

- **P1-W01–W07 done + verified** in `product/apps/web` (Next.js 15 App Router, React 19, TypeScript strict, next-intl). 176 unit/component tests, ESLint (including a rule that bans colour literals outside the theme module), `tsc --noEmit` and the production build pass in the pinned Node 22 container (`scripts\web.ps1 run check`, `run build`); 16 new gateway-level smoke steps pass in `scripts\smoke.ps1`.
- What exists: theme tokens validated again in the web app and emitted as CSS variables (W02); en/hi/ar catalogs with a parity test (same keys, same placeholders, no untranslated copy, no brand names, every module/role/error covered; W03); app shell with top bar, icon rail at tablet widths, collapsible sidebar on desktop, modal drawer on phones, facility-scope chip (W04); Keycloak sign-in/out through a BFF with server-held tokens, API proxy `/bff/api/<service>/…` ([ADR-015](../adr/015-web-bff-session.md); W05); all ten R1 modules as routes with role-aware visibility, direct-URL access checks and empty states that say what to do next (W06); RTL smoke for Arabic, both automated (smoke script, message tests) and by hand in a browser at phone and tablet widths (W07).
- **Verified in a real browser against the running stack:** sign-in as admin and as QC inspector (return-to-page works; Keycloak page opens in the user's language), forced temporary-password change, role-specific navigation (inspector sees Overview/Inventory/QC/Scan only), no-access page on a direct URL, Arabic switch (RTL layout, popover and drawer mirrored, focus moves into the drawer), sign-out ends the Keycloak session (login form is shown again), and no token appears in gateway logs.
- **Defect found and fixed during verification:** the first sign-out sent `id_token_hint` in the redirect URL, which put a JWT in the gateway access log. Replaced by a back-channel logout (no token in any URL). A middleware redirect with a relative `Location` crashed the Next.js runtime; sign-in redirects are now done by the page (authorisation never depended on middleware). Unmatched `/auth/*` and `/api/*` paths must not fall through to the web catch-all (Keycloak admin console got a 308 from Next); the web router now excludes them.
- **Known limits (by design, recorded):** facility scope is shown but not switchable until the Facilities module has names to show; logo/favicon URLs are accepted only as same-site paths and render once the asset route exists (P2-C03); no server-side session store (see ADR-015 consequences); `timeZone` is UTC until the platform service exposes the tenant's zone (resolved with P2-C04); CI wiring (P1-Q*) not done yet, so the checks run locally via the scripts.

### 2026-10-06 (service scaffolds)

- **P1-S03, S04, S05, S06 and the API half of S07 done + verified:** svc-catalog, svc-inventory, svc-workflow, svc-qr, svc-notification generated by product/scripts/new_service.py (identical structure: Alembic baseline + outbox, `GET /info`, health, OpenAPI, tests, Compose `migrate-<svc>` + `svc-<svc>`, gateway route). Each has unit tests plus real-Postgres integration tests (migrations applied; an event written through enqueue_event lands in that service's outbox). Notification has no outbox (it consumes; R1 emits no events). The worker is not an HTTP API and is next (Kafka relay).
- **Verification:** scripts/smoke.ps1 (real Keycloak token through the gateway for all six services: 200 with token, 401 without or with garbage, OpenAPI published, health and Keycloak admin not exposed) passes; erify-privileges.sql passes and was shown to fail when violations are injected (service cannot use another service's schema; no app role can run DDL; worker can only read/update/delete outboxes).
- **Findings:** (1) the shared Postgres test helper must mirror the roles' search_path (ALTER DATABASE ... SET search_path), otherwise a superuser test connection cannot see the unqualified outbox. (2) Docker Desktop on Windows does not deliver file-change events for bind mounts, so Traefik does not reload 20-api.yml after edits; restart the gateway in local dev (Linux servers are unaffected).

### 2026-10-06 (Phase 1 services begin)

- **Done + verified:** P1-S01 `wms-common` (58 tests, ruff + strict mypy clean; shared `wms_common.testing` helpers for service tests). P1-S02 `svc-platform` scaffold: tenants/branding/flags/outbox migration, `GET /me`, `GET /tenants/me`, health, shared `python-service.Dockerfile`, `migrate-platform` + `svc-platform` Compose services, gateway route `/api/platform/`.  
- **End-to-end check (real Keycloak token via the gateway):** `/me` returns claims; missing/garbage token → 401 problem+json; `/healthz` and `/readyz` are not reachable through the gateway; tenant query runs as `wms_platform_app`. Privilege checks in `infra/postgres/bootstrap/verify-privileges.sql (now covers every service)` all pass (app has DML but no DDL; worker reads/updates/deletes `outbox` only; other services cannot see `platform`).  
- **Defect found and fixed:** role `search_path` was the service schema only, which would have silently turned CITEXT comparisons case-sensitive (operators live in `public`). Now `<schema>, public`; `public` has no CREATE for anyone.  
- Tooling: `scripts/check.ps1` / `scripts/check.sh` run format, lint, types and tests in the pinned `tools` container (no local Python or Poetry needed).  
- **P1-S09 done + verified** (53 platform tests incl. real-Postgres integration; 59 library tests): one-shot `seed-platform` job creates tenant, branding and host mappings from required `SEED_*` env (no brand defaults in code; idempotent; never overwrites admin edits); public `GET /bootstrap` (host/param/single-tenant resolution, ETag + cache headers); admin `GET /branding`; validated theme tokens (CSS-injection safe); `tenant_hosts` table (migration 0002). Verified through the gateway with the Flagestrator/Stockgate seed on `localhost` and `stockgate.flagestrator.com`.  
- Real-run finding: a logging `extra` key named `created` collides with `LogRecord` (job exited 1 after committing). Fixed; rule: use prefixed `extra` keys.  
- Open for later: asset upload and the `/assets/{logo|favicon}` route (P2-C03); rate limiting for public endpoints at the gateway (with I04 hardening); QR scheme is `wms://` (neutral, independent of product name; changing it after labels are printed needs a legacy-prefix accept list in svc-qr).  
- Next (superseded above): replicate the scaffold for catalog / inventory / workflow / qr / notification / worker (P1-S03..S07).

### 2026-10-05 (owner decisions during build)

- Keycloak served under `/auth` via gateway (admin/master not public); per-service DB roles approved; initial git commit approved. Recorded in [ADR-014](../adr/014-per-service-db-roles-and-keycloak-path.md).  
- Implemented + verified from a clean `up -d`: `db-roles` job (14 roles, cross-schema denial, real password login), OpenBao per-service `db/<svc>` secrets (108 allow/deny checks), Keycloak at `/auth` (only `wms` realm public; issuer = public URL).  
- Carry into S01: `OIDC_ALLOWED_ISSUERS` list + internal JWKS URL. Migrations grant the worker access to `outbox` only.  
- Remaining infra: I04 prod overlay, I05 obs profile, I11 gateway routes for web and APIs (with the services).

### 2026-10-05 (Phase 1 infra, later)

- `git init` done (`main`, nothing committed yet).  
- **Done + verified:** P1-I07 OpenBao bootstrap (init/unseal/KV/AppRole/policies/seed; `verify.sh` 45 allow/deny checks OK; idempotent), P1-I08 Keycloak realm (token carries `tenant_id`, `facility_scopes`, `roles`, aud `wms-api`; dev demo users per role), P1-I09 topic catalog (`topics.txt` drives kafka-init; partitions/retention applied).  
- Remaining infra: I04 prod overlay, I05 obs profile, I11 gateway routes (needs services).  
- **Gaps to resolve during build:** (1) per-service Postgres roles (currently one shared credential in OpenBao); (2) Keycloak public URL on the server host (`stockgate.flagestrator.com`) and token `iss` vs internal JWKS URL: services must validate a configured issuer and fetch JWKS via the internal URL; (3) Keycloak login-page theming for white-label.

### 2026-10-05 (Phase 1 kickoff)

- Sign-off recorded; Phase 1 started. Source layout is under `product/` (corrected after owner feedback; earlier files were briefly at repo root).  
- Done in `product/infra`: P1-I01 (folders), P1-I02 (`.tool-versions`), P1-I03 (base + dev Compose: postgres, kafka + topic init, openbao, keycloak, objectstore, mailpit, traefik), P1-I06 (redis profile), P1-I10 (bucket init), P1-I12 (`.env.example`). Verified: all containers healthy; topics and buckets created.  
- MinIO images no longer available → SeaweedFS (owner choice), [ADR-013](../adr/013-s3-object-storage-seaweedfs.md).  
- Still to do in infra: I04 prod overlay, I05 obs, I07 OpenBao bootstrap/policies, I08 Keycloak realm, I09 topic catalog doc, I11 gateway routes.  
- Local toolchain differs from pins (Python 3.10, Node 24, no Poetry); services/web build in containers with the pinned versions.

### 2026-10-05 (latest)

- Q8 settled as **C′** after owner noted mixed expiry within a pack and one supplier QR per pack; Q8b/Q8c answered.  
- Design updated: pack = container, `expiry_groups`, `serial_items.expiry_at`, SKU `tracking_mode` (`lot_quantity|serialized_item|expiry_group`), supplier QR profiles.  
- **Next:** owner signs checklist (P0-03) → P0-06 authorizes Phase 1. Agent: P0-05 ADR addenda.

### 2026-10-05 (later)

- Owner answered Q1–Q3, Q5–Q7, Q9–Q10, Q12–Q23.  
- Clarifications requested for Q4, Q8, Q11 — options documented.  
- R1 scope expanded: camera + offline scan; image tar.gz; Stockgate/Flagestrator seed.  
- **Next:** owner picks Q4/Q8/Q11 → sign checklist → P0-06.

### 2026-10-05 (earlier)

- Created `docs/planning/` package.

---

## Related

- [Gap analysis](00-gap-analysis-readiness.md)  
- [Implementation plan](implementation-plan.md)  
- [Tasks list](tasks-list.md)  
- [Decisions](decisions-2026-10-05.md)
- [Decisions: orders, invoicing and tax](decisions-2026-10-09-orders.md)
