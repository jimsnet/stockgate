# Implementation plan

**Status:** Draft — pending answers to [open questions](00-gap-analysis-readiness.md#6-open-questions-need-your-answers)  
**Goal:** Deliver Release 1 (`1.0.0`) as a product-grade, Docker-deployable WMS per design docs.

## 1. Principles

- No application code until design sign-off **or** explicit authorization to start Phase 1 with listed assumptions.  
- Product-grade slices only (live data, authZ, QC gate, white-label, i18n).  
- Infra and contracts before deep domain UI.  
- Tracking via [tasks-list.md](tasks-list.md) + [tracking-status.md](tracking-status.md).

## 2. Workstreams

| Stream | Owns |
|--------|------|
| **WS-Infra** | Compose/Helm later, OpenBao, Kafka, Postgres, Keycloak, SeaweedFS, Mailpit, gateway, OTel profile |
| **WS-Platform** | svc-platform (tenant, branding, bootstrap, `/me`) |
| **WS-Domain** | catalog, inventory, workflow, qr, worker, notification |
| **WS-Web** | Next.js shell, modules, i18n, theme, scan/QC UX |
| **WS-QA** | Testcontainers, e2e, i18n key CI, acceptance checklist |
| **WS-Release** | Versioning, changelogs, runbooks |

## 3. Phases (aligned with design/13)

### Phase 0 — Planning & sign-off (current)

- Complete gap Q&A  
- Sign docs checklist  
- Freeze R1 scope assumptions  

**Exit:** Questions answered; tracking status “Phase 0 = Done”; Phase 1 authorized.

### Phase 1 — Foundation (~2–4 weeks depending on capacity)

1. Monorepo + tooling (Python + Node versions pinned)  
2. `infra/docker` Compose profiles: `dev`, `prod-compose`, `obs`, `redis`  
3. OpenBao policies + bootstrap; Kafka topics doc; Keycloak realm JSON  
4. Service skeletons: health, OpenAPI stub, OTel toggle, JWKS auth middleware  
5. Next.js: login BFF, shell, drawer/sidebar, bootstrap theme, en/hi/ar skeletons  
6. CI: lint, typecheck, unit stub, image build, vuln scan  
7. Mailpit test send path  

**Exit:** Criteria in design/13 Phase 1.

### Phase 2 — Release 1 domain (~4–8 weeks)

1. Catalog masters + facility tree  
2. Inventory ledger, packs, `-N` QR, pending QC / available  
3. Workflow: receive, QC, issue+FEFO, transfer  
4. Scan actions + print labels  
5. Overview live KPIs  
6. Settings branding  
7. Outbox → Kafka → notification  
8. Integration + e2e (J1–J7)  
9. Acceptance checklist execution  

**Exit:** `1.0.0` tag.

### Phase 3 — Release 2 (later)

Cycle counts, Helm/HA, procurement light, PITR drills, perf suite — per design/13.

## 4. Milestone map

| Milestone | Marker | Approx gate |
|-----------|--------|-------------|
| M0 | Planning closed | Q&A + sign-off |
| M1 | “Hello authenticated shell” | Phase 1 exit |
| M2 | “Receive → QC → Available” | Vertical slice |
| M3 | “Consume + Transfer + Scan” | Core ops |
| M4 | “R1 RC” | Acceptance green on staging |
| M5 | “R1 GA” | `1.0.0` + runbooks |

## 5. Dependencies

```text
OpenBao/Kafka/Postgres/Keycloak
        ↓
   Auth middleware + platform bootstrap
        ↓
   Catalog ──→ Inventory ←── Workflow
        ↓           ↓
       QR ←─────────┘
        ↓
      Web modules + e2e
```

## 6. Risks & mitigations

| Risk | Mitigation |
|------|------------|
| QC/pack edge cases change mid-build | Resolve G08 before inventory posting code |
| Infra sprawl (Kafka+OpenBao) slows local DX | Document min profiles; optional obs/redis |
| i18n incomplete at ship | Decide Q9 early; CI key parity from Phase 1 |
| Scope creep (Helm, ZPL) | Park in R2 |
| Offline scan + camera in R1 | Explicit tasks; slice after online scan happy path |

## 7. Settled decisions (2026-10-05)

See [decisions-2026-10-05.md](decisions-2026-10-05.md) and [tracking-status.md](tracking-status.md).

- R1: Docker Desktop + server Compose; hosts `localhost` and `stockgate.flagestrator.com`.  
- Single tenant, multi-warehouse.  
- QC fail: quarantine **or** return (operator choice).  
- Issue approval: tenant setting; re-QC on transfer default **off**.  
- i18n: full EN/HI/AR; seed branding Stockgate / Flagestrator.  
- Poetry; one Postgres multi-schema; Keycloak everywhere; OpenBao on volume; single-node Kafka.  
- GHA; images as `release/images/*.tar.gz`.  
- Devices: desktop + tablet; **camera required**; **offline scan queue in R1**.  
- Phase 1 code starts only after checklist sign-off.  
- Q4=D, Q11=A, **Q8=C′** (by SKU: serialized → per-unit QR/expiry; bulk → expiry groups; pack is a container; supplier QR = pack alias with per-supplier profiles). All Q1–Q23 settled.

## Related

- [Gap analysis](00-gap-analysis-readiness.md)  
- [Tasks list](tasks-list.md)  
- [Tracking](tracking-status.md)
