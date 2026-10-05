# wms-common

Shared runtime library for every Python service. It holds the cross-cutting, security-sensitive
behaviour once, so services cannot drift apart.

| Module | Responsibility |
|---|---|
| `settings` | Typed env configuration (`ServiceSettings`); services subclass it |
| `openbao` | AppRole login, KV v2 reads, one re-login on 403 |
| `db` | Async SQLAlchemy engine from OpenBao credentials; transactional `session()` |
| `auth` | JWT verification (asymmetric only, issuer allow-list, audience, mandatory `tenant_id`), JWKS cache |
| `scopes` | Facility-scope matching (`*`, `WH-01`, `WH-01.*`) |
| `context` | FastAPI dependencies: `CurrentPrincipal`, `require_roles`, `Session` |
| `errors` | RFC 9457 problem+json with stable `code` values |
| `log` | JSON logging, secret redaction, request-id propagation |
| `health` | `/healthz` (liveness) and `/readyz` (dependency probes) |
| `telemetry` | OpenTelemetry, off by default, lazily imported |
| `outbox` | Transactional outbox table helper and event envelope |
| `migrate` | Alembic `env.py` helper (runs as the schema owner role) |
| `app` | `create_app()` factory that wires all of the above |

## Develop

No local Python or Poetry is required; use the pinned toolbox container (from `product/`):

```sh
docker compose --env-file .env -f infra/docker/docker-compose.yml --profile tools run --rm tools \
  sh -c "cd packages/wms-common && poetry install -q && ruff check . && mypy src && pytest"
```

The suite needs no external services.
