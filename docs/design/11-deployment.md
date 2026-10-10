# 11 — Deployment (Docker · Cloud · On-Prem)

## 1. Goal

Ship **identical application images** for laptop, on-premises, and cloud. Only configuration, secrets (via **OpenBao**), and external managed services differ.

## 2. Runtime inventory (open source)

| Component | Image / tech | Purpose |
|-----------|--------------|---------|
| web | Custom Next.js image | UI |
| gateway | `traefik:v3` | Ingress |
| svc-platform / catalog / inventory / workflow / qr / notification | Custom FastAPI | Domain APIs |
| worker | Custom Python | Outbox→Kafka, jobs |
| postgres | `postgres:16` | System of record |
| kafka | Apache Kafka (KRaft) | Event bus / decoupling |
| openbao | `openbao/openbao` | Secret store |
| keycloak | `quay.io/keycloak/keycloak` | IdP |
| objectstore | `chrislusf/seaweedfs` (S3 API) | Logos/labels |
| mailpit | `axllent/mailpit` | Capture SMTP (dev/QA or when `MAIL_MODE=mailpit`) |
| redis | `redis:7` | **Optional** cache / rate-limit |
| otel-collector | `otel/opentelemetry-collector-contrib` | Telemetry pipeline (**optional**/toggleable) |
| tempo / prometheus / grafana / loki | OSS backends | When `obs` profile enabled |
| migrate-* | One-shot Alembic | Schema |

## 3. Target Compose topology

```text
services:
  gateway
  web
  svc-platform
  svc-catalog
  svc-inventory
  svc-workflow
  svc-qr
  svc-notification
  worker
  postgres
  kafka
  openbao
  keycloak
  objectstore
  objectstore-init
  mailpit                 # when MAIL_MODE=mailpit
  redis                   # profile: redis
  otel-collector          # profile: obs
  prometheus/grafana/...  # profile: obs
  migrate-*
```

### Overlays and profiles

| Name | Kind | Purpose |
|------|------|---------|
| `docker-compose.dev.yml` | overlay | Publishes infrastructure ports on loopback, demo users, HTTP on :80 |
| `docker-compose.prod.yml` | overlay | Hardened (implemented): TLS edge and HSTS, only the gateway published, `preflight` refuses dev defaults and a missing certificate, Keycloak in production mode, read-only/non-root/capability-less app containers with memory limits, capped logs, OpenBao audit to stdout, Mailpit only with `--profile mailpit`. Runbook: [deploy-prod.md](../../release/runbooks/deploy-prod.md) |
| `prod-k8s` | Helm | Equivalent for Kubernetes (planned) |
| `obs` | profile | Implemented (P1-I05): OpenTelemetry Collector (redacts credential attributes), Tempo (traces, 7 days), Prometheus (metrics, 15 days), Grafana with both data sources provisioned. Enable with `TELEMETRY_ENABLED=true` plus `--profile obs`. Dev overlay publishes Grafana on `127.0.0.1:3001` and Prometheus on `127.0.0.1:9090`; production publishes nothing (SSH tunnel). Logs stay on stdout (size-capped); a log backend is not part of R1 |
| `redis` | profile | Start Redis only when cache/rate-limit is required |
| `mailpit` | profile (prod overlay only) | Mail catcher for isolated QA |

Environment files: `.env.example` is the development sample (http://localhost); `infra/env/prod.env.example` is the production sample, turned into `.env` by `scripts/init-env.sh prod --host <name>` (fills the host and generates all secrets). `PUBLIC_ORIGINS` drives the Keycloak redirect URIs through the `keycloak-config` job, so a new host needs no realm edit.
Telemetry can also be disabled with apps running and collector absent: `TELEMETRY_ENABLED=false` / `OTEL_SDK_DISABLED=true`.

## 4. Repo layout

All product source, infrastructure, and runtime config live under **`product/`**. Paths such as `apps/`, `services/`, and `infra/` elsewhere in the docs are relative to `product/`.

```text
WareHouse-Management/
  docs/                      # design, ADRs, planning (no code)
  release/                   # release notes, image tarballs
  tests/                     # cross-cutting test strategy / e2e
  product/                   # the product itself
    apps/web/
    services/{platform,catalog,inventory,workflow,qr,notification,worker}/
    packages/
    infra/
      docker/
        docker-compose.yml        # base stack (profiles: redis, obs)
        docker-compose.dev.yml    # dev overlay: publishes ports
        docker-compose.prod.yml   # hardened overlay (preflight, TLS edge, limits)
      postgres/init/  openbao/{config,policies,bootstrap}/  kafka/
      keycloak/realm/  otel/  gateway/dynamic/  mail/
    .env.example  .tool-versions  data/ (git-ignored runtime state)
```

The dev and prod environments are **overlay files**; `redis` and `obs` are Compose **profiles**. Run Compose from `product/`.

## 5. Configuration

Bootstrap env (minimal; sensitive values live in **OpenBao** in prod):

```dotenv
PUBLIC_WEB_URL=
PUBLIC_API_URL=
OPENBAO_ADDR=http://openbao:8200
OPENBAO_AUTH_METHOD=approle
OPENBAO_ROLE_ID=
OPENBAO_SECRET_ID=          # bootstrap only; prefer K8s auth in cluster

KAFKA_BOOTSTRAP_SERVERS=kafka:9092

TELEMETRY_ENABLED=false
OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4317
OTEL_SERVICE_NAMESPACE=wms

MAIL_MODE=mailpit
# When MAIL_MODE=smtp, host/user/password loaded from OpenBao:
# secret/data/wms/{env}/smtp

REDIS_ENABLED=false
REDIS_URL=redis://redis:6379/0

KEYCLOAK_URL=
KEYCLOAK_REALM=wms
DEFAULT_TENANT_SLUG=
```

Secrets **not** stored long-term in compose `.env` for production: Postgres passwords, SeaweedFS keys, SMTP passwords, OIDC client secrets—those are OpenBao paths mounted/read at runtime.

### OpenBao layout and bootstrap (implemented)

KV v2 at `secret/`; paths `secret/wms/<env>/…`:

| Path | Contents | Readable by |
|------|----------|-------------|
| `db/<service>` | host, port, database, schema, owner (DDL/migrations) and app (DML) usernames + passwords | that service only (`db-bootstrap` job reads all) |
| `s3` | endpoint, region, access/secret key, buckets | platform, qr |
| `smtp` | host, port, user, password, from, starttls | notification, worker |
| `oidc/web`, `oidc/worker` | Keycloak client id/secret | web / worker |
| `oidc/notification` | Keycloak client `wms-notification` id/secret (service account with only `realm-management` `view-users`, to find who to e-mail) | notification |
| `app` | qr_signing_key, session_secret, data_encryption_key | all services |

One AppRole and one policy (`wms-<service>`, files in `infra/openbao/policies/`) per service. The one-shot `openbao-init` job (`infra/openbao/bootstrap/bootstrap.sh`) initializes, unseals, loads policies, issues AppRole credentials (files `/approle/<service>/role_id` and `secret_id` in the `openbao-approle` Docker volume), and seeds missing secrets (generating random per-service DB passwords). It is idempotent and never overwrites existing secrets. `verify.sh` checks every service's allow/deny matrix.

Init/unseal/root material is written to `OPENBAO_KEYS_DIR` (git-ignored, decision Q15). Dev uses 1 share / threshold 1; production uses 5/3 with distributed custodians or auto-unseal. After an OpenBao container restart in dev, run `docker compose … run --rm openbao-init` to unseal.

**Database roles.** The one-shot `db-roles` job (`infra/postgres/bootstrap/db-roles.sh`) reads `db/<service>` from OpenBao and creates `wms_<svc>_owner` (owns the schema, used by migrations) and `wms_<svc>_app` (DML only; default privileges cover tables the owner creates) for platform, catalog, inventory, workflow, qr, notification and worker. A service cannot read or write another service's schema. The worker gets schema USAGE everywhere; each service's migration grants it access to that service's `outbox` table only. Re-running the job rotates passwords. The Postgres superuser stays in `.env` (operator-supplied), not in OpenBao. Keycloak has its own role and database.

Keycloak cannot read OpenBao, so the OIDC client secrets are supplied once via env (`WMS_WEB_CLIENT_SECRET`, `WMS_WORKER_CLIENT_SECRET`) and used by both the realm import and the OpenBao seed.

## 6. Startup order

1. OpenBao available + secrets seeded/unsealed  
2. Postgres healthy → migrate jobs  
3. Kafka healthy → ensure topics  
4. Keycloak realm import (served at `/auth` behind the gateway; admin console and master realm are not routed publicly)  
5. SeaweedFS buckets  
6. Mailpit (if `MAIL_MODE=mailpit`)  
7. APIs + worker + notification consumers  
8. Optional Redis / otel-collector  
9. Gateway publishes traffic  

Readiness: DB required; Kafka required for worker/notification; Redis only if `REDIS_ENABLED=true`; OTel collector only if telemetry enabled.

## 7. Cloud notes

| Concern | Approach |
|---------|----------|
| Postgres | Managed PG; creds in OpenBao |
| Kafka | Self-managed or managed Kafka/MSK-compatible; same client config |
| Secrets | OpenBao in-cluster **or** OpenBao pointing at cloud KMS seal |
| Object storage | S3 API; SeaweedFS or any S3 service |
| Telemetry | Customer OTLP endpoint; disable local collector |
| Mail | `MAIL_MODE=smtp` with corporate relay from OpenBao |

## 8. On-prem notes

- Air-gapped: preload images (incl. OpenBao, Kafka, Mailpit, otel-collector).
- Backup: Postgres PITR + SeaweedFS + OpenBao storage + Keycloak export + Kafka topic retention policy.
- NTP required (JWT + Kafka).
- Resource baseline (small single-site): size for Postgres + Kafka + OpenBao + APIs (capacity-test; often ≥ 8 vCPU / 32 GB).

## 9. Security hardening checklist

- [x] Released images contain compiled code only, no readable source ([ADR-017](../adr/017-no-readable-code-in-images.md))
- [x] Non-root containers  
- [ ] OpenBao sealed/auto-unseal policy documented (open decision, see runbook); [x] audit device enabled (prod overlay)  
- [ ] Kafka internal-only; ACL/SASL in prod  
- [x] Keycloak admin not public  
- [x] Postgres/Kafka/OpenBao not published in prod overlay  
- [x] Image scanning in CI (Trivy, P1-Q02)  
- [ ] Telemetry redaction: no secrets/PII in span attributes  

## 10. Production checklist (pre go-live)

- [ ] Secrets only in OpenBao; example values rotated  
- [ ] `MAIL_MODE` set intentionally (Mailpit never accidental in customer prod unless required for isolated QA)  
- [ ] Kafka topics + retention verified  
- [ ] Telemetry on or off per customer ops policy  
- [ ] Redis enabled only with justification  
- [ ] Backup/restore drill (Postgres + OpenBao + SeaweedFS)  
- [ ] Release 1 acceptance criteria signed  

## Related

- [Architecture](03-system-architecture.md)
- [ADR-007 OpenBao](../adr/007-openbao-secrets.md)
- [ADR-008 Kafka](../adr/008-kafka-decoupling.md)
- [ADR-009 OTel](../adr/009-otel-toggleable.md)
- [ADR-010 Mail](../adr/010-mail-transport.md)
- [ADR-011 Redis](../adr/011-optional-redis.md)
- [NFR](12-nfr.md)
