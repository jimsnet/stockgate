# Warehouse Management Platform — Documentation Index

Planning and design for a **product-grade** warehouse management system (WMS). Implementation begins only after these documents are reviewed and accepted.

**Quality stance:** Ship production-ready services, contracts, security, and operability—not a disposable prototype.  
**Legacy reference (capabilities only):** `../inventory-management-platform`  
**Product stack:** Python microservices · PostgreSQL · Keycloak · OpenBao · Kafka · Next.js · optional OTel/Redis · Mailpit/SMTP · Docker

---

## Document map

### Design (`design/`)

| # | Document | Purpose |
|---|----------|---------|
| 01 | [Vision & Scope](design/01-vision-and-scope.md) | Goals, personas, QC rule, journeys J1–J7, success criteria |
| 02 | [Capability Analysis](design/02-gap-analysis.md) | Legacy reference vs product requirements |
| 03 | [System Architecture](design/03-system-architecture.md) | Microservices topology, boundaries, integration |
| 04 | [Domain Model](design/04-domain-model.md) | Bounded contexts, entities, workflows |
| 05 | [Data Model](design/05-data-model.md) | PostgreSQL schemas, tenancy, ledger design |
| 06 | [API Design](design/06-api-design.md) | Service APIs, contracts, versioning, events |
| 07 | [Auth & Security](design/07-auth-and-security.md) | Keycloak, RBAC, scopes, audit |
| 08 | [Frontend UX](design/08-frontend-ux.md) | Next.js modules, navigation, UX principles |
| 08a | [UI Specs](mySpecs/UI_Specs.md) | Shell, dashboard, charts, empty states, **mobile/tablet** |
| 09 | [Branding & Theming](design/09-branding-and-theming.md) | Configurable product/company/logo/colors |
| 10 | [Internationalization](design/10-internationalization.md) | English, Hindi, Arabic (incl. RTL) |
| 11 | [Deployment](design/11-deployment.md) | Docker Compose, cloud/on-prem, ops |
| 12 | [Non-Functional Requirements](design/12-nfr.md) | Performance, reliability, observability |
| 13 | [Implementation Roadmap](design/13-implementation-roadmap.md) | Phased delivery + Release 1 acceptance checklist |
| 14 | [Product Engineering Standards](design/14-product-engineering-standards.md) | Definition of done, CI, coding/quality rules |

### Other docs folders

| Path | Purpose |
|------|---------|
| [planning/](planning/) | Gap analysis, implementation plan, tasks, tracking |
| [ADRs](adr/) | Architecture decision records |
| [diagrams/](diagrams/) | Diagram exports / notes |
| [mySpecs/](mySpecs/) | Detailed UI and other specialist specs |

## Folder conventions (repo root)

| Path | Role |
|------|------|
| `docs/` | Documentation root (this index) |
| `docs/design/` | Product & engineering design (01–14) |
| `docs/planning/` | Implementation plan, tasks, status tracking |
| `docs/adr/` | ADRs |
| `docs/mySpecs/` | Specialist specs (e.g. UI) |
| `product/` | The product itself: `apps/`, `services/`, `packages/`, `infra/` |
| `release/` | Release notes, versioning, runbooks |
| `tests/` | Test strategy, quality gates, e2e scenarios |

Application source (`services/`, `apps/`, `infra/`, etc.) lives under `product/` and is built after design sign-off (granted 2026-10-05).

## Design principles (non-negotiable)

1. **Product-grade by default** — no demo APIs, no hardcoded metrics, no “fix later” on security for business paths.
2. **No hardcoded brand** — product name, company name, logo, and colors come from configuration/theme tokens.
3. **Multi-tenant enforced** — every business entity carries tenant context; APIs and tests prove isolation.
4. **Immutable inventory ledger** — stock changes are events with actor, source document, and idempotency keys.
5. **AuthZ everywhere** — Keycloak issues tokens; gateway and services enforce roles and warehouse scopes.
6. **Cloud and on-prem parity** — same Docker images; config + OpenBao secrets differ.
7. **i18n complete for supported locales** — EN / HI / AR including Arabic RTL; missing keys fail CI.
8. **Operable** — health probes, Kafka decoupling, toggleable OTel, Mailpit/SMTP, backup/restore.
9. **Secrets in OpenBao** — not long-lived in git or plain prod env files.
10. **Redis only if needed** — never as the domain event bus.

## Review checklist

- [x] Vision & scope accepted (product-grade stance)
- [x] Capability analysis accepted (feature backlog)
- [x] Architecture & service boundaries accepted
- [x] Domain + data model accepted
- [x] Auth/RBAC model accepted
- [x] Branding + i18n approach accepted
- [x] Deployment + NFR accepted
- [x] Engineering standards accepted
- [x] Roadmap / release slices accepted

When all boxes are checked, proceed to implementation per [roadmap](design/13-implementation-roadmap.md).
