# 02 — Capability Analysis (Legacy Reference → Product)

## Purpose

Map capabilities observed in the legacy reference app to **product requirements** for this platform. The legacy app is a discovery input only—not a codebase to evolve and not a definition of done.

**Legacy reference:** `inventory-management-platform` (React/Vite + Express/tRPC + Drizzle/MySQL + Manus OAuth)

## Legend

| Status in legacy | Meaning |
|------------------|---------|
| Demo | UI/API existed with hardcoded or seed-only behavior |
| Partial | Some DB path; incomplete business rules |
| Missing | Implied/documented but not implemented |
| UX keep | Interaction pattern worth preserving in the product |
| Replace | Must be designed and built to product standard |

---

## 1. Capability matrix

| Capability | Legacy | Product requirement |
|------------|--------|---------------------|
| Operations console | UX keep | Next.js app with real routed modules |
| Warehouse scope selector | Demo (UI only) | Scope filters all queries; enforced server-side |
| Dashboard metrics | Demo hardcoded | Live aggregates + caching; never hardcoded |
| Inventory by location | Partial | Balances: on-hand, reserved, available, quarantine |
| Product / lot history | Partial | Full movement ledger with actor & references |
| Consumption FEFO/FIFO preview | Demo | Real allocation engine over live stock |
| Confirm / fulfill consumption | Missing | Draft → approve → fulfill; ledger + balances |
| Stock receipt / putaway | Missing | First-class inbound workflow |
| Transfers | Partial | Ship / in-transit / receive state machine |
| Serialized items | Schema only | Receive, scan, status lifecycle |
| Stock issues | Unused schema | Full issue lifecycle with reservations |
| QR generate | Client-only concept | Template-driven; tenant branding on labels |
| QR persist / resolve | Partial / prefix hack | DB identity service |
| Camera scanner | Placeholder | Browser scanner + keyboard wedge |
| Print studio | UX keep | Configurable templates; no hardcoded brand |
| Auth | Manus OAuth | Keycloak OIDC + BFF session |
| RBAC / warehouse scope | Missing | Realm roles + facility scopes; tested |
| Multi-tenant | Column only | Enforced tenancy + isolation tests |
| Procurement | Stub | Release 2 light module |
| Settings | Stub | Release 1 branding/locale/facilities |
| i18n | Missing | EN / HI / AR + RTL; CI key checks |
| Theming / white-label | Hardcoded brand | Config-driven themes |
| Database | Docs≠code (MySQL) | PostgreSQL only |
| Deployment | Sample Dockerfile | Production Compose + Helm |

---

## 2. Product gaps closed by design

### Master data
- UoM model; typed facility hierarchy; reorder policies; enforced `tenant_id`; branding entity + asset store.

### Inventory engine
- Atomic ledger + balance updates; real FEFO/FIFO; reservations; **QC hold until pass**; quarantine/reject; idempotency; actor on every mutation.
- Departments allocate **QC-cleared available only**.

### Workflows
- Receipt → pending QC → QualityInspection pass/fail → available.
- Issue approval; paired transfers; cycle counts (R2); optional cost objects/departments.
- Scan-driven actions: received, transferred, quality checked, consumed.

### Identity & QR
- Exact-value resolve against `qr.identities`.
- **Block QR** for packs (20/50/N) and **item QRs** with suffix `-1`…`-N` from base item code.
- Configurable URI scheme; labels use tenant branding.

### Platform
- No proprietary runtime coupling; microservice deployables; OpenBao secrets; Kafka decoupling; toggleable OTel; Mailpit/SMTP; CI/CD.

---

## 3. UX patterns retained (productized)

1. Console mental model — Overview, Inventory, Consumption, Warehouses, Scan, QR/Print, Settings.
2. Allocation preview before commit.
3. Scope-first navigation.
4. QR + print as first-class ops tools.
5. API-first mutations — UI never mutates stock locally.

---

## 4. Prioritized product backlog

### P0 — Release 1 (must ship)

1. Tenancy + Keycloak authZ + facility scopes  
2. Facility + SKU masters  
3. Receipt + pending QC + QC pass/fail → available  
4. FEFO/FIFO allocate + fulfill on QC-cleared only (+ reservations)  
5. Transfer state machine (scan-supported)  
6. QR block + `{base}-1`…`-N` explode, resolve, scan actions  
7. Branding config + theme tokens + settings UI  
8. i18n EN/HI/AR  
9. Observability baseline + CI quality gates  

### P1 — Release 2

10. Cycle count / adjustments  
11. Label template admin  
12. Procurement / reorder light  
13. Integration outbox at scale  
14. HA / PITR runbooks  

### P2 — Later

15. ASN/EDI, wave picking, advanced analytics, offline sync  

---

## 5. Anti-patterns rejected

- Dual DB dialects  
- Public inventory APIs  
- Hardcoded dashboard/allocation payloads  
- Product names or brand colors in source  
- “Happy path only” without idempotency, authZ, or tenant isolation tests  
- Shipping UI against fake backends as a product release  

## Related

- [Vision & Scope](01-vision-and-scope.md)
- [Domain Model](04-domain-model.md)
- [Engineering Standards](14-product-engineering-standards.md)
- [Roadmap](13-implementation-roadmap.md)
