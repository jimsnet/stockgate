# 01 — Vision & Scope

## 1. Vision

Deliver a **product-grade, white-label, multi-tenant Warehouse Management Platform** that organizations can brand as their own, operate in English, Hindi, or Arabic, and deploy on any cloud or on-premises Docker environment with production operability (security, audit, observability, backup).

The platform turns inventory operations—receiving, putaway, on-hand visibility, allocation (FEFO/FIFO), consumption, transfers, QR identity, and printing—into **auditable, API-first workflows** backed by PostgreSQL and secured by Keycloak.

## 2. Product stance

This repository builds the **commercial/operational product**, not a prototype, spike, or UI mock with fake backends.

| Expectation | Meaning |
|-------------|---------|
| Real persistence | All operator flows read/write PostgreSQL |
| Real security | Business APIs require authZ from first release |
| Real allocation | FEFO/FIFO computed from live lots/serials |
| Real branding | Runtime configuration; zero fixed product identity in code |
| Real i18n | Supported locales complete and CI-enforced |
| Real ops | Health, metrics, logs, traces, migrations, runbooks |

A legacy codebase (`inventory-management-platform`) informed **capability discovery** only. It is not forked, extended, or treated as a quality baseline. See [Capability Analysis](02-gap-analysis.md).

## 3. Goals

| Goal | Description |
|------|-------------|
| G1 | End-to-end inventory operations with ledger-accurate stock |
| G2 | Microservice architecture deployable via Docker Compose and Kubernetes |
| G3 | Keycloak SSO, roles, and warehouse/location scopes |
| G4 | White-label theming (name, logo, colors) with zero brand hardcoding |
| G5 | Complete i18n: English, Hindi, Arabic (RTL) |
| G6 | Full operational workflows: inbound, fulfill, transfer, cycle count, settings |
| G7 | Cloud and on-prem parity through config, not forks |
| G8 | Production operability: SLOs, observability, backup/restore, secure defaults |

## 4. Non-goals (v1 product boundary)

- Full ERP/finance (GL posting, AP/AR)
- Carrier TMS / last-mile delivery optimization
- Native mobile apps (responsive web + scanner-friendly UI first)
- Hardware vendor lock-in (generic label templates; ZPL adapters as extension)
- Proprietary IdP as the only option (Keycloak first; OIDC federation supported)

Non-goals do **not** excuse incomplete security, demo data in APIs, or missing audit for in-scope workflows.

## 5. Personas

| Persona | Primary goals |
|---------|---------------|
| Operator | Receive, putaway, scan QR to record receive / transfer / QC / consume, print labels |
| Quality inspector | Inspect inbound stock; pass/fail QC so stock becomes available (or rejected) |
| Supervisor | Approve short picks, transfer exceptions, QC overrides, cycle count variances |
| Department consumer | Draw only **QC-cleared available** stock for their department/cost object |
| Inventory planner / viewer | On-hand vs available (QC-held) visibility, shortage risk |
| Tenant admin | Branding, users/roles, facilities, locales, QC/QR rules |
| Platform operator | Deploy, backup, monitor, upgrade (on-prem or cloud) |

## 5b. Stock availability rule (non-negotiable)

Incoming stock is **not** available for consumption by departments until it **passes Quality Check (QC)**.

| State | Meaning | Consumable? |
|-------|---------|-------------|
| Received / pending QC | Physically in warehouse; awaiting or in inspection | No |
| QC failed / rejected | Failed inspection; held or return path | No |
| QC passed (cleared) | Released to available pool | Yes |
| Reserved / in transit / consumed | Downstream lifecycle | Per status rules |

Allocation (FEFO/FIFO) and department issues may only pick **QC-cleared available** quantity.

## 5c. Critical journeys (Release 1)

### J1 — Receive inbound (scan-first)

1. Sign in → select warehouse scope.  
2. Operator scans the **supplier pack QR** (or an internal block/item QR), or creates receipt lines manually. A supplier code already received is rejected as a duplicate.  
2a. Operator confirms expiry: one date for the whole pack (default) or **split into expiry groups** / per-unit dates; the supplier QR profile may pre-fill lot/expiry.  
3. Scan action **Mark received** → items move to **pending QC** (on-hand ↑; **available stays 0** for that qty).  
4. System mints/prints QR identities as needed (see J6).  
5. Overview shows on-hand ↑ and **QC hold** for uncleared qty.

### J2 — Quality check gate

1. Quality inspector opens QC queue (or scans QR → **Mark quality checked**).  
2. Inspect; record pass or fail (reason codes on fail).  
3. **Pass** → stock **available** for departments.  
4. **Fail** → blocked (rejected/quarantine); not allocatable.  
5. Ledger/audit records actor, timestamp, and QC decision.

### J3 — Consume with FEFO (QC-cleared only)

1. Create issue for SKU/qty (cost object / department).  
2. Preview allocation (FEFO/FIFO) over **QC-cleared available** only.  
3. Submit/approve as required.  
4. Fulfill via UI **or scan → Mark consumed**.  
5. Ledger out; history shows actor and document.

### J4 — Transfer (scan-supported)

A transfer changes **where** stock is, **who holds it**, or both:

- *Relocation*: rack A1 → rack B3 in the same warehouse, or warehouse A → warehouse B, same owner.  
- *Custody hand-over*: storehouse → production-store, production-store ⇄ production-floor, stockyard/storehouse → archive store (archived stock leaves "available").  
- *Both*: e.g. storehouse in building 1 → production-floor in building 2.

1. Create transfer from (location, store) to (location, store) with a reason (or scan → **Mark transferred**).  
2. The transfer must match a tenant-configured **transfer route** (no hard-coded source/destination pairs).  
3. Ship → in transit; the receiving party scans **Mark received** at the destination (always two steps, even rack to rack).  
4. QC clearance is preserved; if the route has `re_qc`, stock returns to pending QC at the destination.

### J5 — Scan operations hub

| Scan action | Effect |
|-------------|--------|
| Mark received | Inbound / destination receive |
| Mark transferred | Ship / confirm transfer |
| Mark quality checked | QC pass (or fail with reason) |
| Mark consumed | Fulfill / department draw |

Scan → resolve → allowed actions for role + status → confirm with idempotency key → optional reprint.

### J6 — QR identity: blocks and per-item suffixes

| Kind | Meaning |
|------|---------|
| **Block QR** | One code for a pack/set of N units (e.g. 20, 50). Usually the **supplier's** QR stored as the pack alias; may also be an internal code |
| **Item QR** | One code per unit (serialized SKUs; we print) |
| **Group QR** (optional) | Internal label for one expiry group inside a pack (bulk SKUs with mixed expiry) |

A pack is a container: units/groups inside may share one expiry or have different ones. FEFO always works on units/groups, never on the pack as a whole.

When individual item QRs are required for a set of size N from base code `B`: mint **`B-1` … `B-N`** (each its own QR). Optional separate block QR for the pack. Scanning a block can act on the whole set; scanning `-k` acts on that unit only.

### J7 — Rebrand & language

Admin updates product name/logo/colors; operator switches `en` / `hi` / `ar` (RTL for Arabic); shell updates without redeploy.

### Journey coverage

| Journey | Operator | Quality inspector | Supervisor | Department consumer |
|---------|----------|-------------------|------------|---------------------|
| J1 Receive | Primary | — | Exception | — |
| J2 QC gate | Assist (scan) | Primary | Override | — |
| J3 Consume | Primary | — | Approve | Requesting party |
| J4 Transfer | Primary | Re-QC if policy | Exception | — |
| J5 Scan hub | Primary | Primary (QC) | — | Limited |
| J6 QR mint/print | Primary | — | — | — |

## 6. Release scope

### Release 1 — Foundation + core operations (shippable)

- Tenant + branding configuration (admin-editable)
- Keycloak login / logout / RBAC / facility scopes
- Facility hierarchy (warehouse → zone → bin/location)
- SKU master (lot-tracked and serialized)
- Stock receipt (inbound) with lot/block/serial and QR issuance; stock held in **pending QC**
- **Quality check gate** — only QC-passed stock becomes available for department consumption
- On-hand / pending QC / reserved / available visibility
- Consumption: draft → approval → FEFO/FIFO over QC-cleared stock → fulfill (UI or scan)
- Transfers: relocation (rack to rack, warehouse to warehouse), custody hand-over between stores/departments (storehouse, production-store, production-floor, stockyard, archive) and combinations; tenant-configurable routes; always ship → in-transit → receive; scan-supported; stages exchanged between services over Kafka
- QR: block codes and per-item suffix codes (`{base}-1`…`{base}-N`); scan actions for received / transferred / QC / consumed
- Dashboard from live aggregates
- Settings: branding, locale defaults, facility admin basics
- EN / HI / AR UI + RTL for Arabic
- Observability baseline (health, logs, metrics, traces)
- Automated tests for ledger invariants, QC gate, and tenant isolation

### Release 2 — Expansion

- Cycle count / adjustment with approvals
- Label template management
- Procurement light / reorder signals
- Cost objects / project dimension
- Outbox integrations at scale
- HA Keycloak and advanced Postgres PITR runbooks

### Later

- ASN/EDI inbound, wave picking, slotting optimization
- Advanced analytics / BI export
- Multi-region HA beyond single-node Kafka (R1 uses single-node)

**R1 includes** offline scan queue and camera scanning (see planning decisions).

## 7. Success criteria (product)

1. Operators receive stock (scan), QC clears it, departments consume via FEFO, and QR labels print—with full audit and no demo payloads.
2. Stock pending QC is never allocatable; failed QC cannot be consumed.
3. Block QR and per-item suffix QRs (`{base}-1`…`{base}-N`) resolve and drive scan actions correctly.
4. Same images run in hardened Compose/K8s profiles; secrets in OpenBao; Postgres not exposed publicly.
5. Rebrand (name, logo, colors) is configuration-only.
6. Locale switch to Hindi/Arabic works end-to-end; Arabic is RTL; CI fails on missing translation keys.
7. Unauthenticated, under-scoped, and cross-tenant access attempts are denied and tested.
8. Release 1 acceptance checklist in [Implementation Roadmap](13-implementation-roadmap.md) is all green before a version is tagged.

## 8. Constraints & assumptions

- Python 3.12+ for services; FastAPI for HTTP APIs.
- PostgreSQL 16+ as system of record.
- Keycloak 24+ (OIDC) for identity.
- Next.js (App Router) for the web UI.
- **OpenBao** for secrets; **Kafka** for async decoupling.
- **OpenTelemetry** + otel-collector for monitoring (enable/disable via config).
- **Redis optional** (cache/rate-limit only when needed).
- Object storage (SeaweedFS on-prem; S3-compatible in cloud) for logos and label assets.
- Mail: **axllent/mailpit** or real SMTP via `MAIL_MODE`.
- Docker images as the unit of deployment; Compose + Helm both first-class for production topologies.

## 9. Related documents

- [Capability Analysis](02-gap-analysis.md)
- [System Architecture](03-system-architecture.md)
- [Product Engineering Standards](14-product-engineering-standards.md)
- [Roadmap](13-implementation-roadmap.md)
