# Architecture Decision Records

| ADR | Title | Status |
|-----|-------|--------|
| [001](001-postgres-as-system-of-record.md) | PostgreSQL as system of record | Accepted |
| [002](002-keycloak-oidc.md) | Keycloak for authentication and roles | Accepted |
| [003](003-fastapi-nextjs.md) | FastAPI + Next.js | Accepted |
| [004](004-ledger-first-inventory.md) | Ledger-first inventory | Accepted |
| [005](005-white-label-config.md) | Config-driven white-label branding | Accepted |
| [006](006-mvp-service-consolidation.md) | Independent domain services (product) | Accepted |
| [007](007-openbao-secrets.md) | OpenBao secret store | Accepted |
| [008](008-kafka-decoupling.md) | Kafka for async decoupling | Accepted |
| [009](009-otel-toggleable.md) | Toggleable OpenTelemetry | Accepted |
| [010](010-mail-transport.md) | Mailpit or real SMTP | Accepted |
| [011](011-optional-redis.md) | Redis only when necessary | Accepted |
| [012](012-pack-container-and-expiry-tracking.md) | Pack is a container; expiry on unit or expiry group | Accepted |
| [013](013-s3-object-storage-seaweedfs.md) | S3 object storage via SeaweedFS (replaces MinIO) | Accepted |
| [014](014-per-service-db-roles-and-keycloak-path.md) | Per-service DB roles; Keycloak under `/auth` | Accepted |
| [015](015-web-bff-session.md) | Web app as BFF; tokens stay on the server | Accepted |
| [016](016-branded-keycloak-login-theme.md) | Branded Keycloak login theme (no custom credential form) | Accepted |
| [017](017-no-readable-code-in-images.md) | Released images contain no readable source of our code | Accepted |

Product stance: decisions optimize for a **shippable production system**. Add new ADRs as numbered files; supersede rather than rewrite history.
