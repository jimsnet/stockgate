# Warehouse Management Platform

Product-grade, white-label **Warehouse Management System** for multi-tenant inventory operations. Deployable on any cloud or on-premises Docker environment.

| Layer | Product standard |
|-------|------------------|
| Frontend | Next.js (App Router), i18n EN/HI/AR, config-driven theming |
| APIs | Python FastAPI microservices with OpenAPI contracts |
| Data | PostgreSQL ledger-first inventory |
| Identity | Keycloak OIDC, RBAC, facility scopes |
| Secrets | OpenBao |
| Events | Apache Kafka (transactional outbox) |
| Objects | S3-compatible (SeaweedFS on-prem) |
| Telemetry | OpenTelemetry → otel-collector (enable/disable) |
| Mail | axllent/mailpit **or** real SMTP (`MAIL_MODE`) |
| Cache | Redis **optional** |
| Edge | Traefik with TLS |

## Quality bar

This is a **shippable product**, not a prototype or demo shell.

- Every stock mutation is durable, idempotent, and audited.
- AuthN/AuthZ is enforced on all business APIs from the first release slice.
- Branding, locales, and themes are configuration—never hardcoded product identity.
- Secrets come from OpenBao; domain decoupling uses Kafka.
- Telemetry is first-class but switchable per environment.
- CI gates: lint, typecheck, unit/integration tests, image build, security scan.

## Repository status

**Phase 0 — Product design (current).**  
Application source starts only after [`docs/`](docs/README.md) sign-off.

## Folders

| Path | Purpose |
|------|---------|
| [`docs/`](docs/) | Index + design, ADRs, UI specs |
| [`product/`](product/) | The product: `apps/`, `services/`, `packages/`, `infra/` (source and runtime config) |
| [`release/`](release/) | Versioning, changelogs, runbooks |
| [`tests/`](tests/) | Cross-cutting test strategy and quality gates |

## Legacy capability reference

`../inventory-management-platform` is a **legacy UX/capability reference only**. Requirements are restated in [`docs/design/02-gap-analysis.md`](docs/design/02-gap-analysis.md).

## Next step

Complete the review checklist in [`docs/README.md`](docs/README.md), then authorize **Phase 1** (Compose profiles including OpenBao, Kafka, optional OTel/Redis, Mailpit/SMTP, Keycloak, platform service, Next.js shell, CI gates).
