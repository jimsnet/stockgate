# Tasks list (WBS)

Stable task IDs. Status is maintained in [tracking-status.md](tracking-status.md), not by deleting rows here.

**Legend (status values used in tracking):** `Todo` · `In progress` · `Blocked` · `Done` · `Deferred`

---

## Phase 0 — Planning

| ID | Task | Stream | Depends |
|----|------|--------|---------|
| P0-01 | Complete open-question answers (Q1–Q23) | Planning | — |
| P0-02 | Record decisions in tracking decisions log | Planning | P0-01 |
| P0-03 | Sign design review checklist in `docs/README.md` | Planning | P0-02 |
| P0-04 | Freeze R1 scope (in/out: Helm, camera, ZPL, offline, email events) | Planning | P0-01 |
| P0-05 | ADR addenda for G08/G09/G11 if answers change design | Design | P0-01 |
| P0-06 | Authorize Phase 1 start | Planning | P0-03 or explicit waiver |

---

## Phase 1 — Foundation

### Infra

| ID | Task | Stream | Depends |
|----|------|--------|---------|
| P1-I01 | Create monorepo folders `product/apps/`, `product/services/`, `product/infra/`, `product/packages/` | WS-Infra | P0-06 |
| P1-I02 | Pin Node 22 + Python 3.12 in tooling docs / `.tool-versions` or equivalent | WS-Infra | P1-I01 |
| P1-I03 | Docker Compose base + `dev` profile (Postgres, Kafka, OpenBao, Keycloak, SeaweedFS, Mailpit, Traefik) | WS-Infra | P1-I01 |
| P1-I04 | Compose `prod-compose` hardened profile | WS-Infra | P1-I03 |
| P1-I05 | Compose `obs` profile (otel-collector + backends) | WS-Infra | P1-I03 |
| P1-I06 | Compose `redis` optional profile | WS-Infra | P1-I03 |
| P1-I07 | OpenBao policies + secret path layout + bootstrap script | WS-Infra | P1-I03 |
| P1-I08 | Keycloak realm JSON (roles, clients, tenant/facility claims) | WS-Infra | P1-I03 |
| P1-I09 | Kafka topic catalog + init | WS-Infra | P1-I03 |
| P1-I10 | SeaweedFS bucket init for branding/labels | WS-Infra | P1-I03 |
| P1-I11 | Gateway routes for web + `/api/*` | WS-Infra | P1-I03 |
| P1-I12 | `.env.example` (non-secret) documenting OpenBao/Kafka/Mail/OTel flags | WS-Infra | P1-I03 |

### Services scaffold

| ID | Task | Stream | Depends |
|----|------|--------|---------|
| P1-S01 | Shared Python lib: config, JWKS auth, problem+json, OTel toggle, health | WS-Domain | P1-I01 |
| P1-S02 | Scaffold `svc-platform` (FastAPI + Alembic schema `platform`) | WS-Platform | P1-S01, P1-I03 |
| P1-S03 | Scaffold `svc-catalog` | WS-Domain | P1-S01 |
| P1-S04 | Scaffold `svc-inventory` | WS-Domain | P1-S01 |
| P1-S05 | Scaffold `svc-workflow` | WS-Domain | P1-S01 |
| P1-S06 | Scaffold `svc-qr` | WS-Domain | P1-S01 |
| P1-S07 | Scaffold `svc-notification` + `worker` | WS-Domain | P1-S01, P1-I09 |
| P1-S08 | OpenAPI stub published per service | WS-Domain | P1-S02–P1-S07 |
| P1-S09 | Platform bootstrap + branding seed API (read path) | WS-Platform | P1-S02, P1-I07 |
| P1-S10 | Mailpit test notification path (`MAIL_MODE=mailpit`) | WS-Domain | P1-S07 |

### Web

| ID | Task | Stream | Depends |
|----|------|--------|---------|
| P1-W01 | Next.js app scaffold (App Router, TS) | WS-Web | P1-I01 |
| P1-W02 | ThemeProvider from bootstrap tokens | WS-Web | P1-W01, P1-S09 |
| P1-W03 | i18n next-intl en/hi/ar message skeletons + CI key check | WS-Web | P1-W01 |
| P1-W04 | Shell: top bar, responsive sidebar/drawer, scope placeholder | WS-Web | P1-W02 |
| P1-W05 | Keycloak OIDC BFF login/logout session | WS-Web | P1-W01, P1-I08 |
| P1-W06 | Route stubs for all R1 modules + empty states | WS-Web | P1-W04 |
| P1-W07 | RTL smoke for `ar` | WS-Web | P1-W03, P1-W04 |

### CI / QA foundation

| ID | Task | Stream | Depends |
|----|------|--------|---------|
| P1-Q01 | CI pipeline: lint, typecheck, unit stub, build images | WS-QA | P1-I01 |
| P1-Q02 | Container vulnerability scan gate | WS-QA | P1-Q01 |
| P1-Q04 | Script to `docker save` / `docker load` images ↔ `release/images/*.tar.gz` | WS-Release | P1-Q01 |
| P1-Q05 | Compose env samples for `localhost` and `stockgate.flagestrator.com` host bootstrap | WS-Infra | P1-I03 |

---

## Phase 2 — Release 1 domain

### Catalog & platform

| ID | Task | Stream | Depends |
|----|------|--------|---------|
| P2-C01 | Facilities CRUD + tree API | WS-Domain | P1-S03 |
| P2-C02 | SKU + UoM + QC/QR policy fields | WS-Domain | P1-S03 |
| P2-C05 | Stores (custody units): CRUD, default store, `allocatable` flag, department link | WS-Domain | P1-S03 |
| P2-C03 | Branding update API + SeaweedFS upload | WS-Platform | P1-S09, P1-I10 |
| P2-C04 | Settings UI: branding, locale, facilities | WS-Web | P2-C01, P2-C03 |

### Inventory & QC

| ID | Task | Stream | Depends |
|----|------|--------|---------|
| P2-D01 | Lots / packs / serials schema + migrations | WS-Domain | P1-S04 |
| P2-D02 | Ledger + balances keyed by (facility, store) (pending_qc, available, reserved) | WS-Domain | P2-D01 |
| P2-D03 | Idempotent post transaction command API | WS-Domain | P2-D02 |
| P2-D04 | FEFO/FIFO allocation preview | WS-Domain | P2-D02 |
| P2-D05 | Reservations | WS-Domain | P2-D04 |
| P2-D06 | QC pass/fail posting rules + tests | WS-Domain | P2-D02 |
| P2-D07 | Block QR + explode `{base}-1…-N` | WS-Domain | P1-S06, P2-D01 |

### Workflow

| ID | Task | Stream | Depends |
|----|------|--------|---------|
| P2-F01 | Inbound receipt draft/post + scan received | WS-Domain | P2-D03, P2-D07 |
| P2-F02 | Quality inspection queue + complete | WS-Domain | P2-D06, P2-F01 |
| P2-F03 | Stock issue draft/allocate/approve/fulfill | WS-Domain | P2-D04, P2-D05, P2-D06 |
| P2-F04 | Transfers: relocation, custody hand-over (incl. archive store), tenant transfer routes, two-step ship/receive over Kafka events (workflow <-> inventory), re-QC policy | WS-Domain | P2-D03, P2-C05, P1-S07 |
| P2-F05 | Outbox writer + worker → Kafka | WS-Domain | P1-S07, P2-F01 |
| P2-F06 | Notification consumer (approval/QC events as scoped) | WS-Domain | P2-F05, P1-S10 |

### QR / scan / print

| ID | Task | Stream | Depends |
|----|------|--------|---------|
| P2-Q01 | Resolve + allowed actions API | WS-Domain | P2-D07 |
| P2-Q02 | Scan action API (received/transferred/QC/consumed) | WS-Domain | P2-Q01, P2-F01–P2-F04 |
| P2-Q03 | Label render PNG/PDF with branding | WS-Domain | P2-C03, P2-D07 |
| P2-Q04 | Web Scan module (wedge + **camera required**) | WS-Web | P2-Q02 |
| P2-Q03a | Supplier QR profiles: per-supplier parser config (opaque / URL-template / GS1 / regex), alias storage unique per tenant+supplier, duplicate-scan handling at receive | WS-Domain | P2-Q03 |
| P2-Q04a | Offline scan queue (store locally, sync when online, idempotent replay) | WS-Web + WS-Domain | P2-Q02, P2-Q04 |
| P2-Q05 | Web Print studio | WS-Web | P2-Q03 |
| P2-Q06 | Web QC + Inbound + Consumption + Transfers modules | WS-Web | P2-F01–P2-F04 |
| P2-Q07 | Overview live KPIs + action queue | WS-Web | P2-D02, P2-F02 |
| P2-Q08 | Inventory browse + mobile card tables | WS-Web | P2-D02 |

### QA / release

| ID | Task | Stream | Depends |
|----|------|--------|---------|
| P2-T01 | Integration tests: idempotency, tenant isolation, QC gate, FEFO | WS-QA | P2-D03–P2-D06 |
| P2-T02 | E2E Playwright J1–J7 smoke | WS-QA | P2-Q04–P2-Q08 |
| P2-T03 | i18n complete en/hi/ar for R1 surfaces | WS-Web | P2-Q06 |
| P2-T04 | TELEMETRY on/off verification | WS-QA | P1-I05 |
| P2-T05 | Execute R1 acceptance checklist on staging | WS-QA | P2-T01–P2-T04 |
| P2-T06 | Backup/restore runbook drill | WS-Release | P1-I03 |
| P2-T07 | Tag `1.0.0-rc` then `1.0.0` + changelog | WS-Release | P2-T05 |

---

## Phase 3 — Release 2 (backlog IDs reserved)

| ID | Task | Stream |
|----|------|--------|
| P3-01 | Cycle counts + adjustments | WS-Domain |
| P3-02 | Helm chart + HA Keycloak guidance | WS-Infra |
| P3-03 | Procurement light / reorder | WS-Domain |
| P3-04 | Label template admin | WS-Web |
| P3-05 | Performance test suite vs NFR | WS-QA |
| P3-06 | PITR backup drill documented | WS-Release |

---

## Related

- [Implementation plan](implementation-plan.md)  
- [Tracking status](tracking-status.md)
