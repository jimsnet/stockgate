# 12 â€” Non-Functional Requirements

Product SLOs and quality attributes for cloud and on-prem deployments. Targets apply to **Release 1** unless noted.

## 1. Performance

| Scenario | Target |
|----------|--------|
| Bootstrap + authenticated first paint | p95 < 2.5s (broadband) |
| Balance list (â‰¤ 10k lots, filtered/paginated) | p95 < 400 ms |
| Allocation preview (single SKU) | p95 < 250 ms |
| Post receipt (â‰¤ 100 lines) | p95 < 800 ms |
| Issue fulfill (â‰¤ 50 allocation lines) | p95 < 800 ms |
| Concurrent operators per tenant | â‰¥ 100 |
| Gateway overhead | p95 < 20 ms added latency |

Horizontal scale of stateless APIs; Postgres sized and indexed per [data model](05-data-model.md).

## 2. Reliability

- All stock-mutating APIs are **idempotent** (`Idempotency-Key`).
- Ledger and balance projections update in one inventory transaction (no silent drift).
- Automated tests prove: no double-post, tenant isolation, FEFO/FIFO ordering.
- RPO â‰¤ 15 minutes with PITR (prod); RTO â‰¤ 1 hour for single-site restore (runbook-tested).
- Failed dependencies surface via readiness probes; gateway stops routing unhealthy instances.

## 3. Availability

| Tier | Expectation |
|------|-------------|
| Production Compose/K8s | â‰¥ 2 replicas of each API; Postgres primary (+ standby recommended) |
| Keycloak | HA mode for multi-node prod; documented single-node risk for small sites |
| Monthly availability objective | 99.5% API (excl. planned maintenance) for standard tier |

## 4. Security

See [Auth & Security](07-auth-and-security.md).

- TLS everywhere outside local `dev`.
- Encryption at rest for Postgres and object storage volumes.
- Dependency and container CVE scanning in CI; critical CVEs block release.
- Secrets only via **OpenBao**â€”never in images or git for production.
- Released images contain compiled code only, no readable source ([ADR-017](../adr/017-no-readable-code-in-images.md)); verified per image in CI and before saving release tarballs.
- Security regression tests: anonymous, wrong-tenant, missing facility scope.

## 5. Observability

- OpenTelemetry instrumentation in all services; export via **otel-collector** when `TELEMETRY_ENABLED=true`.
- When disabled, structured logs + health probes remain mandatory.
- Structured JSON logs: `request_id`, `trace_id` (if enabled), `tenant_id`, `actor_sub`.
- RED metrics per route when telemetry on; business metrics for posts/shortages.
- Trace inventory post path across gateway â†’ workflow â†’ inventory â†’ Kafka produce.
- Alerting: error rate, saturation, replica count, Kafka consumer lag, migration failure, OpenBao seal status.
- Dashboards shipped under `obs` profile / Helm values.

## 6. Usability & i18n

- WCAG 2.2 AA for core operator journeys.
- Complete EN/HI/AR for Release 1 operator + admin surfaces.
- Arabic RTL verified in e2e.
- Empty/error states actionable and translated.

## 7. Maintainability

- OpenAPI is the contract; breaking changes require `/v2`.
- Alembic migrations reviewed; expand/contract for zero/low downtime where possible.
- ADRs for architectural changes.
- Test pyramid enforced in CI (unit, integration, contract, e2e smoke).

## 8. Portability

- No mandatory cloud-vendor SDK on the core path (S3 API client OK).
- All infrastructure endpoints configurable.
- Same artifacts promote through environments.

## 9. Compliance & audit

- Immutable stock audit (who/when/what/document/idempotency key).
- Retention and backup policies documented in `release/runbooks/`.
- Tenant isolation proven by automated tests each release.
- Admin actions on branding/roles are audit-logged.
