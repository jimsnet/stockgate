# Runbook: deploy to production (Docker Compose)

Applies to a single Linux host (on-prem or cloud VM), for example `stockgate.flagestrator.com`. Everything is run from `product/`.

## 1. Prerequisites

- Docker Engine with Compose v2, outbound access to pull images, or the tarballs from `release/images/` (section 6).
- DNS for the public host name pointing at the server; ports 80 and 443 open. Nothing else is published.
- A TLS certificate for the host (full chain) and its private key.
- An SMTP relay (host, port, user, password, from address, STARTTLS) if e-mail is to leave the building.
- NTP running on the host (tokens and Kafka depend on correct time).

## 2. First deployment

```sh
cd product
scripts/init-env.sh prod --host stockgate.flagestrator.com     # writes .env (mode 600) and generates every secret
mkdir -p data/tls && cp /path/to/fullchain.pem data/tls/tls.crt && cp /path/to/privkey.pem data/tls/tls.key
$EDITOR .env                                                   # SMTP_*, SEED_COMPANY_NAME, SEED_PRODUCT_NAME, WMS_VERSION
docker compose --env-file .env -f infra/docker/docker-compose.yml -f infra/docker/docker-compose.prod.yml up -d
```

No certificate yet (test only)? `scripts/tls-selfsigned.sh --host <name>` creates one in `data/tls`; browsers will warn.

The `preflight` job runs first and prints every problem it finds (dev defaults, placeholder secrets, non-https URLs, missing certificate or key); nothing else starts until it passes.

After the first successful start:

1. Remove `SMTP_PASSWORD` from `.env`. It was written to OpenBao (`secret/wms/prod/smtp`) at the first bootstrap and is not read from `.env` afterwards.
2. Copy `data/openbao-keys/init.txt` (unseal key shares and root token) to offline storage held by the key custodians. See "Open decision" below.
3. Create the first administrator in Keycloak (admin console is not public; see section 5).
4. Run `scripts/smoke.ps1 -Base https://<host> -Prod` from an operator machine (PowerShell), or check `https://<host>/login`.

## 3. Day-two operations

| Task | Command |
|------|---------|
| Status | `docker compose ... ps` |
| Logs (size-capped, 5 x 10 MB per container) | `docker compose ... logs -f svc-inventory` |
| Upgrade | set `WMS_VERSION`, load or pull the new images, `docker compose ... up -d` (migrations run as one-shot jobs before each service) |
| Restart after a reboot | OpenBao starts sealed. Run `docker compose ... run --rm openbao-init` to unseal; services reconnect on their own |
| Rotate database passwords | `docker compose ... run --rm db-roles` after changing the values in OpenBao |
| Change the SMTP relay | `bao kv put secret/wms/prod/smtp host=... port=... username=... password=... from=... starttls=true` (needs the root token) |
| Change the public host | edit `PUBLIC_*`, `SEED_HOSTS`, `OIDC_ALLOWED_ISSUERS`, `PUBLIC_ORIGINS`, replace the certificate, `up -d`. Keycloak redirect URIs follow `PUBLIC_ORIGINS` automatically (`keycloak-config` job) |
| Turn on observability | `TELEMETRY_ENABLED=true` in `.env`, then `up -d --profile obs` ... Grafana is internal only: tunnel to the `grafana` container (login `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD`) |
| Isolated QA with a mail catcher | `MAIL_MODE=mailpit` and add `--profile mailpit` |

OpenBao's audit device logs every request to the container log (`docker compose ... logs openbao`); secret values are HMAC'd.

## 4. What the production overlay changes

- Only the gateway publishes ports (443 with TLS 1.2+, HSTS; 80 redirects to https). Postgres, Kafka, OpenBao, Keycloak, SeaweedFS and every service stay on the internal network.
- Application containers run non-root with a read-only root filesystem, all capabilities dropped, `no-new-privileges`, memory and process limits.
- Keycloak runs in production mode; demo users are never created (that job exists only in the dev overlay).
- Mailpit is off unless the `mailpit` profile is given.
- Images are pinned (`postgres:16-alpine`, Kafka 3.9.0, OpenBao 2.1.0, Keycloak 26.0, SeaweedFS 4.48, Mailpit v1.31.4, Traefik v3.2).

## 5. Keycloak administration

The admin console and the master realm are deliberately not routed through the gateway. Reach it with an SSH tunnel to the container network, for example:

```sh
docker compose ... exec keycloak /opt/keycloak/bin/kcadm.sh config credentials --server http://localhost:8080/auth --realm master --user "$KEYCLOAK_ADMIN"
```

or publish it temporarily on loopback with an extra overlay file containing `keycloak: { ports: ["127.0.0.1:8081:8080"] }` and tunnel to it. Remove the overlay afterwards.

## 6. Offline / air-gapped servers

On a build machine: `scripts\release-images.ps1 -Version 0.1.0 -IncludeInfra`. Copy `release/images/` to the server, then `scripts/load-images.sh release/images` (verifies `SHA256SUMS` before loading), set `WMS_VERSION` and start as above.

## Open decision

All OpenBao unseal key shares are written next to each other in `data/openbao-keys/init.txt`, and the bootstrap job uses them to unseal automatically. That is convenient for a single host but means the shares are not separately held. For real key custody either move the shares offline after first start and unseal manually, or use auto-unseal with a KMS or HSM. Which model the owner wants is not decided yet.
