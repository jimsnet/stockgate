# Product

The product itself: application source, infrastructure, and runtime configuration. Design, ADRs and planning stay in [`../docs/`](../docs/).

Paths like `apps/`, `services/`, `infra/` in the docs are relative to this folder.

| Path | Contents |
|------|----------|
| `apps/web/` | Next.js UI |
| `services/` | FastAPI services and worker |
| `packages/` | Shared libraries (e.g. API clients, UI kit) |
| `infra/` | Docker Compose, Postgres init, OpenBao, Kafka, Keycloak, gateway, OTel |
| `.env.example` | Non-secret config template (copy to `.env`) |
| `data/` | Local runtime state, git-ignored |

## Run the stack (dev)

From this folder:

```powershell
Copy-Item .env.example .env       # then set the secrets marked in the file
docker compose --env-file .env -f infra/docker/docker-compose.yml -f infra/docker/docker-compose.dev.yml up -d --build
scripts\smoke.ps1                  # end-to-end check through the gateway
```

Open http://localhost and sign in with one of the demo users from the dev overlay (e.g. `admin@example.com` with `DEV_USER_PASSWORD`; Keycloak asks for a new password on first sign-in).

On Docker Desktop for Windows, run `docker compose ... restart gateway` after editing `infra/gateway/dynamic/*.yml`
(bind mounts do not deliver file-change events there; Linux hosts reload automatically).

## Develop

No local Python, Poetry or Node is needed; everything runs in a pinned container.

| Task | Command |
|------|---------|
| Format, lint, types, tests for all Python projects | `scripts\check.ps1` (or name projects: `scripts\check.ps1 services/svc-platform`) |
| Web app: lint, types, unit tests (first run: `scripts\web.ps1 ci`) | `scripts\web.ps1 run check` (also run by `scripts\check.ps1`) |
| Web app: production build, single test file | `scripts\web.ps1 run build` / `scripts\web.ps1 run test -- src/lib/theme.test.ts` |
| Rebuild and restart the web container | `docker compose ... up -d --build web` |
| New API service (project, migrations, tests, Compose, gateway route) | `python scripts/new_service.py <name> "<description>" [--no-outbox]`, then `poetry lock` in the tools container |
| Database privilege model | `Get-Content infra/postgres/bootstrap/verify-privileges.sql \| docker compose ... exec -T postgres psql -U <user> -d wms -f -` |

Integration tests use the running Compose Postgres (a throw-away database per run); they skip when it is not up.

## Design references

| Topic | Document |
|-------|----------|
| Personas, QC rule, journeys | [`../docs/design/01-vision-and-scope.md`](../docs/design/01-vision-and-scope.md) |
| Domain / QC / QR rules | [`../docs/design/04-domain-model.md`](../docs/design/04-domain-model.md) |
| Deployment and layout | [`../docs/design/11-deployment.md`](../docs/design/11-deployment.md) |
| UI / responsive specs | [`../docs/mySpecs/UI_Specs.md`](../docs/mySpecs/UI_Specs.md) |
