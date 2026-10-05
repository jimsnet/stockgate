# 13 — Implementation Roadmap

## Rule

**No application code until design docs are accepted** (checklist in [docs README](../README.md)).  
Every phase delivers **product-grade** slices—no prototype backends, no hardcoded business payloads.

---

## Phase 0 — Design sign-off (current)

- [x] Folders: `docs/`, `product/`, `release/`, `tests/`
- [x] Vision, capability analysis, architecture, domain, data, API, auth, UX, branding, i18n, deploy, NFR, engineering standards
- [ ] Stakeholder review & ADR acceptance
- [ ] Release 1 scope confirmed

**Exit:** Signed checklist in docs README.

---

## Phase 1 — Production foundation

1. Repo layout (`product/apps/`, `product/services/`, `product/infra/`, `product/packages/`)
2. Compose profiles: `dev`, `prod-compose`, `obs`, `redis`
3. Infra: Postgres, Kafka, OpenBao, Keycloak, SeaweedFS, Mailpit, gateway
4. OpenBao policies + secret bootstrap paths; Kafka topic definitions
5. Services scaffolded: platform, catalog, inventory, workflow, qr, notification, worker (health + OpenAPI + OTel toggle)
6. Next.js: login BFF, shell, theme bootstrap, i18n en/hi/ar
7. CI: lint, typecheck, unit stub, image build, container scan
8. Gateway TLS termination path documented for prod

**Exit:** Authenticated branded shell in three locales; services healthy behind gateway; secrets readable from OpenBao; Mailpit receives a test message when `MAIL_MODE=mailpit`; telemetry off unless `obs` enabled; CI green. No fake inventory APIs.

---

## Phase 2 — Release 1 core operations

1. Catalog: facilities tree, SKUs, UoM, QC/QR policies  
2. Inventory: lots, packs/blocks, serials with `-N` suffixes, balances (pending QC vs available), ledger, reservations, FEFO/FIFO  
3. Workflow: inbound receive; **QC inspections**; issue approve/fulfill; transfer ship/receive  
4. QR: mint block + explode suffixes; resolve; scan actions; branded labels  
5. Platform settings UI: branding, locales, facilities  
6. Live dashboard aggregates (on-hand vs available/QC hold)  
7. Outbox → Kafka + worker + notification (Mailpit/SMTP)
8. Integration + e2e tests for journeys J1–J5
9. Non-prod seed **profiles** (explicitly disabled in prod)
10. Verify `TELEMETRY_ENABLED` on/off behavior in staging

**Exit:** Release 1 acceptance checklist below fully green; version tag `1.0.0-rc` → `1.0.0`.

---

## Release 1 — Acceptance criteria

Ship gate for version `1.0.0`. All items must pass on a **prod-compose** (or staging K8s) deployment with Keycloak and PostgreSQL. Seed data only via explicit non-prod seed job—not hardcoded in services.

### Platform & security

- [ ] Bootstrap returns configurable product name, company name, logo URL, theme tokens, locales.
- [ ] No UI chrome depends on a compiled-in customer brand string or brand color.
- [ ] Login via Keycloak; anonymous calls to business APIs return 401.
- [ ] Wrong-tenant and out-of-scope facility calls return 403; covered by automated tests.
- [ ] Operator / quality_inspector / supervisor / admin role boundaries enforced (QC, fulfill, branding).

### Catalog & stock

- [ ] Create facility hierarchy (warehouse → zone → bin) and SKUs (lot, serialized, block-then-serialize).
- [ ] Post/scan inbound receipt updates on-hand and **pending QC**; available does not increase until QC pass.
- [ ] QC pass moves pending QC → available; QC fail never becomes allocatable.
- [ ] Duplicate post with same `Idempotency-Key` does not double stock.
- [ ] Available quantity equals QC-cleared on-hand minus reserved after each command.

### Allocation, reservations & issues

- [ ] FEFO/FIFO preview and fulfill use **QC-cleared available only**.
- [ ] FEFO preview orders by expiry ascending (nulls last), then received_at.
- [ ] FIFO preview orders by received_at ascending.
- [ ] Approved issues create reservations; fulfill (UI or scan) consumes reservations and writes consumption ledger with actor.
- [ ] Partial shortage path is explicit (no silent under-fulfill without status).

### Transfers, QC & QR

- [ ] Ship/receive transfer moves stock without duplication or loss; re-QC policy honored when enabled.
- [ ] Scan actions supported: mark received, transferred, quality checked, consumed.
- [ ] Block QR represents a set of N units; item QRs for a set use `{base}-1` … `{base}-N`.
- [ ] Generating a set of size N creates N distinct QR identities (and optional block QR).
- [ ] QR resolve returns DB entity (exact value match).
- [ ] Printed/downloaded label uses tenant branding fields and configurable URI scheme.

### Settings & i18n

- [ ] Tenant admin can update branding and see shell reflect changes after refresh/bootstrap.
- [ ] UI complete in `en`, `hi`, `ar` for Release 1 surfaces; CI key parity green.
- [ ] Arabic layout is RTL for shell, inventory table, and primary forms.

### Operability

- [ ] `/health/live` and `/health/ready` on each API service; gateway uses them.
- [ ] Runtime secrets loaded from OpenBao (no prod DB/SMTP passwords only in plain compose env).
- [ ] Domain events flow outbox → Kafka; notification consumer processes a test event.
- [ ] `MAIL_MODE=mailpit` delivers to axllent/mailpit in non-prod; `MAIL_MODE=smtp` documented/tested for real relay.
- [ ] `TELEMETRY_ENABLED=true` exports OTLP via otel-collector; `false` runs without collector.
- [ ] Redis remains off unless explicitly enabled for a justified cache/rate-limit need.
- [ ] Structured logs include request/tenant/actor identifiers on mutating paths.
- [ ] Dashboard shows live aggregates matching DB.
- [ ] Backup/restore runbook executed once on staging (Postgres + OpenBao + SeaweedFS).
- [ ] Container images scanned; no open critical CVEs on release tag.

### Quality gates

- [ ] Unit + integration + e2e smoke green on release pipeline.
- [ ] Changelog and version tags published under `release/`.

---

## Phase 3 — Release 2 expansion

1. Cycle counts + adjustment approvals  
2. Label template admin  
3. Procurement / reorder light + cost objects  
4. Helm chart + HA Keycloak guidance  
5. PITR backup/restore drill documented and executed once  
6. Performance test suite vs NFR targets  

**Exit:** `2.0.0` ready for broader production rollout.

---

## Phase 4 — Scale & deepen

1. ASN/EDI, wave picking (as prioritized)  
2. Advanced analytics exports  
3. Offline scan sync (if required)  
4. Multi-region guidance  

---

## Workstream ownership

| Workstream | Focus |
|------------|-------|
| Platform | Compose/Helm, OpenBao, Kafka, Keycloak, gateway, SeaweedFS, Mailpit/SMTP, optional OTel/Redis |
| Domains | catalog, inventory, workflow, qr, worker |
| Web | Next.js modules, i18n, theming, a11y |
| QA | Quality gates, e2e, ledger/tenant properties |
| Release | Semver, changelogs, runbooks, RC sign-off |

---

## Immediate next step after approval

Phase 1 foundation with **full service boundaries and CI gates**—not a single-process prototype.
