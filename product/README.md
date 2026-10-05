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

## Run the infrastructure stack (dev)

From this folder:

```powershell
Copy-Item .env.example .env
docker compose --env-file .env -f infra/docker/docker-compose.yml -f infra/docker/docker-compose.dev.yml up -d
```

## Design references

| Topic | Document |
|-------|----------|
| Personas, QC rule, journeys | [`../docs/design/01-vision-and-scope.md`](../docs/design/01-vision-and-scope.md) |
| Domain / QC / QR rules | [`../docs/design/04-domain-model.md`](../docs/design/04-domain-model.md) |
| Deployment and layout | [`../docs/design/11-deployment.md`](../docs/design/11-deployment.md) |
| UI / responsive specs | [`../docs/mySpecs/UI_Specs.md`](../docs/mySpecs/UI_Specs.md) |
