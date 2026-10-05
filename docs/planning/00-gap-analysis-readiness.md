# Gap analysis — design readiness → implementation

**Date:** 2026-10-05  
**Scope:** Gaps between current design docs and a build-ready product plan (not the legacy app matrix in [`../design/02-gap-analysis.md`](../design/02-gap-analysis.md)).

## 1. Current baseline

| Area | State |
|------|--------|
| Design docs 01–14 | Present under `docs/design/` |
| ADRs 001–011 | Present |
| UI specs | Present (`docs/mySpecs/UI_Specs.md`) |
| Application code (`product/apps/`, `product/services/`, `product/infra/`) | **Phase 1 started** (infra base stack in progress) |
| CI / Compose / Keycloak realm | **Not started** |
| Design sign-off checklist | **Unchecked** in `docs/README.md` |

## 2. Gap summary

| ID | Gap | Severity | Blocks |
|----|-----|----------|--------|
| G01 | Design review / ADR acceptance not signed | High | Phase 1 start (per roadmap rule) |
| G02 | No repo scaffold (monorepo layout, tooling versions pinned) | High | All coding |
| G03 | OpenAPI contracts not yet authored as artifacts (only markdown) | High | Client generation, contract tests |
| G04 | Alembic migration skeletons / exact DDL not checked in | High | DB bring-up |
| G05 | Keycloak realm export (roles, clients, claims) not authored | High | Auth |
| G06 | OpenBao policies + secret path convention not filed under `infra/` | High | Secrets |
| G07 | Kafka topic catalog (names, partitions, retention) not filed | Medium | Events |
| G08 | QC / pack / suffix QR detailed edge cases underspecified (partial consume of block, mixed QC in pack) | High | Inventory correctness |
| G09 | Multi-tenant resolution (host vs header vs single-tenant deploy) undecided in detail | High | Bootstrap & AuthZ |
| G10 | Facility-scope claim format in Keycloak not finalized (group vs authz services) | Medium | RBAC |
| G11 | Service DB strategy: one Postgres instance + schemas vs DB-per-service for R1 | Medium | Compose / ownership |
| G12 | Hindi/Arabic translation ownership & first-pass vendor vs in-house | Medium | i18n ship gate |
| G13 | Printer / label physical format (PDF only vs ZPL) deferred | Low | Print R1 OK with PDF/PNG |
| G14 | Camera scan library choice not decided | Low | Scan still works with wedge |
| G15 | Helm / K8s deferred to R2 — OK if Compose prod is accepted for R1 | Medium | On-prem topology choice |
| G16 | No threat model / data classification note | Medium | Security review |
| G17 | No capacity model for Kafka+OpenBao+Postgres small-site sizing beyond rough NFR | Low | Hardware quotes |
| G18 | Notification templates & which events email in R1 unclear | Low | notification service |
| G19 | Department / cost-object model depth for R1 unclear | Medium | Consumption UX |
| G20 | Re-QC-on-transfer default policy not chosen | Medium | Transfer + QC (**resolved: default off**) |
| G21 | **Mixed expiry inside one pack** — original design had no expiry on packs/serials, so FEFO only worked at lot level | High | FEFO correctness (**design fixed 2026-10-05**: expiry on unit / `ExpiryGroup`; **Q8 = C′ chosen**) |

## 3. Design coverage vs product journeys

| Journey | Design coverage | Spec gap |
|---------|-----------------|----------|
| J1 Receive + scan | Strong in 01, 04, 06 | Partial putaway UI states |
| J2 QC gate | Strong | Fail disposition (return to vendor vs scrap) TBD |
| J3 Consume FEFO | Strong | Approval required always vs configurable TBD |
| J4 Transfer | Strong | G20 |
| J5 Scan hub | Strong in 01 + UI specs | Offline/poor-network behavior TBD |
| J6 Block + `-N` QR | Strong | Partial block consume / split rules TBD (G08) |
| J7 Branding/i18n | Strong | Translation workflow (G12) |

## 4. Technical readiness

| Layer | Ready to code? | Missing |
|-------|----------------|---------|
| Infra Compose | No | Actual compose files, images pins, healthchecks |
| Platform service | Spec only | Models, alembic, bootstrap API |
| Catalog / inventory / workflow / qr | Spec only | Service skeletons, OpenAPI YAML |
| Web | Spec + UI standard | Next app, design tokens wiring |
| Tests | Strategy only | No suites |
| Release | Placeholders | No VERSION / runbooks yet |

## 5. Recommended order to close gaps

1. Answer open questions (§6 / tracking).  
2. Sign design checklist.  
3. Freeze R1 scope (include/exclude Helm, camera, ZPL, email events).  
4. Author infra stubs + OpenAPI skeletons (Phase 1).  
5. Resolve G08/G09/G11 in short ADRs before inventory coding.

## 6. Open questions (need your answers)

See also [tracking-status.md](tracking-status.md) → *Decisions log*.

### Product / process

1. **Sign-off:** Who formally accepts design (you only, or additional stakeholders)? Target date?  
2. **First deploy target for R1:** laptop Compose demo, single-site on-prem, or cloud VM/K8s?  
3. **Tenancy:** Single-tenant per deployment for v1, or true multi-tenant SaaS from day one?  
4. **Departments:** Is “department / cost object” free text, a master list, or Keycloak group mapping in R1?  
5. **QC fail path:** After fail — quarantine only, forced return document, or both?  
6. **Issue approval:** Always required, never required, or tenant setting (default?)?  
7. **Re-QC after transfer:** Default on or off?  
8. **Block partial consume:** Allow consuming part of a block without exploding to `-N`, or must explode first?  
9. **Languages for R1:** Ship all three fully translated, or EN complete + HI/AR machine-assisted then human review?  
10. **Default branding seed:** Any preferred neutral product/company placeholder strings for non-prod?

### Engineering

11. **Monorepo tool:** pnpm/npm workspaces + uv/poetry for Python, or Nx/Turborepo, or simple folders + Make?  
12. **Python packaging:** Poetry, uv, or pip-tools?  
13. **Postgres layout for R1:** one instance with multiple schemas, or separate DB containers per service?  
14. **Keycloak:** Import realm JSON in Compose for all envs, or external IdP in staging/prod?  
15. **OpenBao:** Dev mode acceptable for local only — preferred seal for on-prem (Shamir vs auto-unseal with what KMS)?  
16. **Kafka:** Bitnami/Apache single-node KRaft for Compose — OK for prod-compose small site, or require 3-broker even on-prem R1?  
17. **CI host:** GitHub Actions, Azure DevOps, GitLab, or other?  
18. **Container registry:** Where will images be pushed?  
19. **Team capacity:** Solo, small team size, or parallel workstreams (web / backend / infra)? Expected hours/week?  
20. **Start coding:** Authorize Phase 1 immediately after you answer, or wait for full design checklist sign-off?

### UX / devices

21. **Primary field device:** Phone, rugged tablet, or desktop+wedge scanner?  
22. **Camera scanning in R1:** Must-have or defer (wedge-only)?  
23. **Offline scan queue:** Required in R1 or later?

---

## Related

- [Implementation plan](implementation-plan.md)  
- [Tasks list](tasks-list.md)  
- [Tracking status](tracking-status.md)  
- [Design roadmap](../design/13-implementation-roadmap.md)
