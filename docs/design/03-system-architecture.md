# 03 — System Architecture

## 1. Style

**Product microservices** behind an API gateway: Next.js BFF/UI, Keycloak identity, PostgreSQL (schema-per-service ownership), **Apache Kafka** for async decoupling, **OpenBao** for secrets, SeaweedFS for objects, and **OpenTelemetry** (optionally enabled) for monitoring.

Each domain service is an **independently deployable** Docker image with its own migrations, health probes, OpenAPI contract, and SLOs. Local and on-prem use Docker Compose; Kubernetes/Helm is a first-class production topology.

```text
                     ┌─────────────────────────────┐
                     │  Browser (Next.js App)      │
                     │  i18n · theme · OIDC PKCE   │
                     └──────────────┬──────────────┘
                                    │
                     ┌──────────────▼──────────────┐
                     │  API Gateway (Traefik)      │
                     │  TLS · JWT · routing · RPS  │
                     └──────────────┬──────────────┘
     ┌──────────┬──────────┬────────┴────┬──────────┬──────────┐
     ▼          ▼          ▼             ▼          ▼          ▼
┌─────────┐┌─────────┐┌─────────┐ ┌─────────┐┌─────────┐┌─────────┐
│platform ││ catalog ││inventory│ │workflow ││   qr    ││ worker  │
│ service ││ service ││+ledger  │ │ service ││ service ││+notify  │
└─────────┘└─────────┘└────┬────┘ └────┬────┘└────┬────┘└────┬────┘
                           │           │          │          │
              ┌────────────▼───────────▼──────────▼──────────▼────┐
              │              PostgreSQL 16+ (per-service schemas)   │
              └──────────────────────────┬──────────────────────────┘
                                         │
   OpenBao (secrets) · Kafka (events) · SeaweedFS · Keycloak
   Redis (optional) · Mailpit or SMTP · OTel Collector (optional profile)
```

## 2. Service catalog (product deployables)

| Service | Responsibility | Tech |
|---------|----------------|------|
| **web** | UI, BFF session, i18n, theme injection | Next.js, TypeScript |
| **gateway** | TLS, routing, rate limit, JWT forward | Traefik v3 |
| **svc-platform** | Tenants, branding, locales, feature flags, `/me` | FastAPI + Postgres |
| **svc-catalog** | Facilities, SKUs, UoM, categories | FastAPI + Postgres |
| **svc-inventory** | Balances, lots, serials, ledger, allocation, reservations | FastAPI + Postgres |
| **svc-workflow** | Receipts, issues, transfers, cycle counts | FastAPI + Postgres |
| **svc-qr** | Identity mint/resolve, label render | FastAPI + Postgres |
| **svc-notification** | Email/webhook for approvals (Mailpit or real SMTP) | FastAPI + Kafka consumer |
| **worker** | Outbox → Kafka publisher, PDF/label jobs, projection rebuilds | Python + Kafka |
| **keycloak** | IdP | Official Keycloak image |
| **openbao** | Secret store (DB creds, SMTP, SeaweedFS keys, client secrets) | `openbao/openbao` |
| **kafka** (+ controller/KRaft) | Domain event bus / decoupling | Apache Kafka |
| **redis** | **Optional** — hot cache / gateway rate-limit backend when needed | Redis 7 |
| **objectstore** | Logos, labels, exports (S3 API) | SeaweedFS |
| **mailpit** | Non-prod / capture SMTP UI | `axllent/mailpit` |
| **otel-collector** | Telemetry pipeline (enable/disable) | OpenTelemetry Collector |

Module boundaries and data ownership are enforced **in separate services from Release 1** (see [ADR-006](../adr/006-mvp-service-consolidation.md)).

## 3. Communication

| Pattern | Use |
|---------|-----|
| Synchronous REST/OpenAPI | UI → gateway → services |
| Posting requests over Kafka | workflow → inventory: `workflow.posting_requested` carries one inventory transaction; inventory answers with the transaction's event or `inventory.posting_rejected`. No direct calls between services (decision Q24) |
| Transactional outbox → **Kafka** | Durable domain events for decoupling |
| Kafka consumers | notification, read-model updates, integrations, workers |
| Redis (optional) | Short-lived cache, optional rate-limit store—**not** the system event bus |

**No shared DB writes across services.** Prefer APIs or Kafka-driven read models for cross-domain reads.

### Event flow

```text
Command TX (Postgres)
  → write business rows + outbox row
  → commit
Worker/relay reads outbox → publish to Kafka topic
Consumers (notification, projections, external) process idempotently
```

## 4. API gateway routes

| Path prefix | Upstream |
|-------------|----------|
| `/` | `web` |
| `/api/platform/*` | svc-platform |
| `/api/catalog/*` | svc-catalog |
| `/api/inventory/*` | svc-inventory |
| `/api/workflows/*` | svc-workflow |
| `/api/qr/*` | svc-qr |
| `/auth/*` | Keycloak |

All `/api/*` require validated JWT except health endpoints and the public branding bootstrap.

## 5. Data ownership

| Data | Owner |
|------|-------|
| Tenant, branding, theme, locale defaults | svc-platform |
| Facilities, SKUs, UoM | svc-catalog |
| Lots, serials, balances, ledger, reservations | svc-inventory |
| Receipt/issue/transfer/count documents | svc-workflow |
| QR identity records | svc-qr |
| Users/credentials/roles | Keycloak (+ profile prefs in platform) |
| Application secrets | OpenBao |
| Domain events in transit | Kafka |

## 6. AuthN / AuthZ flow

```text
User → Next.js BFF → Keycloak (OIDC PKCE)
                   ↓
              Access token (JWT)
                   ↓
           Gateway validates JWT (JWKS)
                   ↓
  Services enforce: tenant_id + roles + facility scopes
```

Details: [Auth & Security](07-auth-and-security.md).

## 7. Secrets (OpenBao)

- **OpenBao** is the product secret store for runtime credentials (Postgres, Kafka, SeaweedFS, SMTP, OIDC client secrets, encryption keys).
- Services authenticate to OpenBao (AppRole / Kubernetes auth / token via bootstrap) and read paths such as `secret/data/wms/{env}/{service}`.
- Compose/K8s injects only the minimal bootstrap credential; **no long-lived DB passwords in git or plain `.env` for prod**.
- Dev may use OpenBao in `-dev` mode or a file backend; prod uses durable storage + unseal policy (see [ADR-007](../adr/007-openbao-secrets.md)).

## 8. Observability (OpenTelemetry — toggleable)

| Signal | Path |
|--------|------|
| Traces / metrics / logs | App OTel SDK → **otel-collector** → backends (Tempo/Prometheus/Loki or customer stack) |
| Health | `/health/live`, `/health/ready` always on (not behind the telemetry toggle) |

**Enable/disable:** controlled by configuration (Compose profile `obs` and/or env such as `OTEL_SDK_DISABLED=true` / `TELEMETRY_ENABLED=false`). When disabled, apps skip exporter setup and collector is not required. When enabled, instrumentation is standard across all services and `web` (server side).

See [ADR-009](../adr/009-otel-toggleable.md).

## 9. Email

| Mode | Behavior |
|------|----------|
| `mailpit` | Send via SMTP to **axllent/mailpit**; capture UI for QA/dev |
| `smtp` | Send via configured real SMTP (host/port/TLS/user/pass from OpenBao) |

`MAIL_MODE=mailpit|smtp` (and related SMTP settings) are configurable per environment. Same notification service code path; transport selected by config ([ADR-010](../adr/010-mail-transport.md)).

## 10. Deployment topologies

| Profile | Purpose |
|---------|---------|
| `dev` | Inner loop; Mailpit; OpenBao dev; Kafka single-node; telemetry optional |
| `prod-compose` | On-prem/single-site hardened Compose |
| `prod-k8s` | Helm |
| `obs` | otel-collector + backends (optional overlay) |
| `redis` | Optional Redis when cache/rate-limit needs justify it |

See [Deployment](11-deployment.md).

## 11. ADR index

| ADR | Decision |
|-----|----------|
| [ADR-001](../adr/001-postgres-as-system-of-record.md) | PostgreSQL only |
| [ADR-002](../adr/002-keycloak-oidc.md) | Keycloak for Auth |
| [ADR-003](../adr/003-fastapi-nextjs.md) | FastAPI + Next.js |
| [ADR-004](../adr/004-ledger-first-inventory.md) | Ledger-first stock |
| [ADR-005](../adr/005-white-label-config.md) | Config-driven branding |
| [ADR-006](../adr/006-mvp-service-consolidation.md) | Independent domain services |
| [ADR-007](../adr/007-openbao-secrets.md) | OpenBao secret store |
| [ADR-008](../adr/008-kafka-decoupling.md) | Kafka for async decoupling |
| [ADR-009](../adr/009-otel-toggleable.md) | Toggleable OpenTelemetry |
| [ADR-010](../adr/010-mail-transport.md) | Mailpit or real SMTP |
| [ADR-011](../adr/011-optional-redis.md) | Redis only when necessary |

## Related

- [Domain Model](04-domain-model.md)
- [API Design](06-api-design.md)
- [Engineering Standards](14-product-engineering-standards.md)
- [Deployment](11-deployment.md)
