#!/bin/sh
# OpenBao bootstrap (idempotent). Runs as the one-shot `openbao-init` Compose service.
#
#  1. Initialize OpenBao if needed; write init/unseal/root material to $KEYS_DIR (mounted volume, NOT in git)
#  2. Unseal
#  3. Enable KV v2 at secret/ and the AppRole auth method
#  4. Load policies from $POLICIES_DIR (one per service)
#  5. Create one AppRole per service; write role_id / secret_id files to $APPROLE_DIR
#  6. Seed secrets under secret/wms/<env>/ if missing (never overwrites existing values)
#
# Dev defaults use a single unseal key. For production set BAO_KEY_SHARES=5 BAO_KEY_THRESHOLD=3,
# store the shares with different custodians, and prefer auto-unseal (KMS/HSM) -- see docs/design/11-deployment.md.

set -eu

BAO_ADDR="${BAO_ADDR:-http://openbao:8200}"
export BAO_ADDR
WMS_ENV="${WMS_ENV:-dev}"
KEYS_DIR="${KEYS_DIR:-/keys}"
APPROLE_DIR="${APPROLE_DIR:-/approle}"
POLICIES_DIR="${POLICIES_DIR:-/policies}"
SHARES="${BAO_KEY_SHARES:-1}"
THRESHOLD="${BAO_KEY_THRESHOLD:-1}"
DB_SERVICES="platform catalog inventory workflow commerce qr notification worker"
# every service plus the one-shot db-bootstrap identity (reads db/* to create Postgres roles)
SERVICES="$DB_SERVICES web db-bootstrap"

log() { echo "[openbao-init] $*"; }

rand() { head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

# --- wait for the API ----------------------------------------------------------
i=0
until { bao status >/dev/null 2>&1; rc=$?; [ "$rc" -ne 1 ]; }; do
  i=$((i + 1))
  [ "$i" -gt 60 ] && { log "OpenBao API not reachable"; exit 1; }
  sleep 1
done

# --- initialize ----------------------------------------------------------------
mkdir -p "$KEYS_DIR" "$APPROLE_DIR"
if bao status -format=json 2>/dev/null | grep -q '"initialized": *true'; then
  log "already initialized"
else
  [ -f "$KEYS_DIR/init.txt" ] && { log "init.txt exists but OpenBao is uninitialized; refusing to overwrite $KEYS_DIR/init.txt"; exit 1; }
  log "initializing (shares=$SHARES threshold=$THRESHOLD)"
  umask 077
  bao operator init -key-shares="$SHARES" -key-threshold="$THRESHOLD" > "$KEYS_DIR/init.txt"
fi

[ -f "$KEYS_DIR/init.txt" ] || { log "missing $KEYS_DIR/init.txt; cannot unseal or log in"; exit 1; }

# --- unseal --------------------------------------------------------------------
if bao status -format=json 2>/dev/null | grep -q '"sealed": *true'; then
  log "unsealing"
  awk '/^Unseal Key [0-9]+:/ {print $NF}' "$KEYS_DIR/init.txt" | head -n "$THRESHOLD" | while read -r key; do
    bao operator unseal "$key" >/dev/null
  done
fi

BAO_TOKEN="$(awk '/^Initial Root Token:/ {print $NF}' "$KEYS_DIR/init.txt")"
export BAO_TOKEN

# --- engines -------------------------------------------------------------------
bao secrets list -format=json | grep -q '"secret/"' || { log "enabling kv-v2 at secret/"; bao secrets enable -path=secret -version=2 kv >/dev/null; }
bao auth list -format=json | grep -q '"approle/"' || { log "enabling approle"; bao auth enable approle >/dev/null; }

# --- audit log (BAO_AUDIT=stdout: every request is logged to the container log, secrets are HMAC'd) ---
if [ "${BAO_AUDIT:-}" = "stdout" ]; then
  bao audit list 2>/dev/null | grep -q '^stdout/' || { log "enabling audit device (stdout)"; bao audit enable -path=stdout file file_path=stdout >/dev/null; }
fi

# --- policies ------------------------------------------------------------------
for f in "$POLICIES_DIR"/*.hcl; do
  name="$(basename "$f" .hcl)"
  bao policy write "$name" "$f" >/dev/null
  log "policy $name"
done

# --- approles ------------------------------------------------------------------
for svc in $SERVICES; do
  role="wms-$svc"
  bao write "auth/approle/role/$role" \
    token_policies="$role" token_ttl=1h token_max_ttl=24h \
    secret_id_ttl=0 secret_id_num_uses=0 >/dev/null
  mkdir -p "$APPROLE_DIR/$svc"
  if [ ! -s "$APPROLE_DIR/$svc/role_id" ]; then
    bao read -field=role_id "auth/approle/role/$role/role-id" > "$APPROLE_DIR/$svc/role_id"
    bao write -f -field=secret_id "auth/approle/role/$role/secret-id" > "$APPROLE_DIR/$svc/secret_id"
    log "issued approle credentials for $svc"
  fi
  chmod 755 "$APPROLE_DIR/$svc"; chmod 644 "$APPROLE_DIR/$svc/role_id" "$APPROLE_DIR/$svc/secret_id"
done

# --- seed secrets (only when absent) -------------------------------------------
seed() { # seed <name> key=value...
  name="$1"; shift
  if bao kv get "secret/wms/$WMS_ENV/$name" >/dev/null 2>&1; then
    log "secret $name exists (kept)"
  else
    bao kv put "secret/wms/$WMS_ENV/$name" "$@" >/dev/null
    log "seeded secret $name"
  fi
}

# Per-service database credentials (generated here, applied to Postgres by the db-roles job).
# owner = migrations/DDL on the service's schema; app = DML only. The Postgres superuser is NOT stored in OpenBao.
for svc in $DB_SERVICES; do
  seed "db/$svc" \
    host="${POSTGRES_HOST:-postgres}" port="${POSTGRES_PORT_INTERNAL:-5432}" \
    database="${POSTGRES_DB:-wms}" schema="$svc" \
    owner_username="wms_${svc}_owner" owner_password="$(rand)" \
    app_username="wms_${svc}_app" app_password="$(rand)"
done

seed s3 \
  endpoint="${S3_ENDPOINT:-http://objectstore:8333}" region="${S3_REGION:-us-east-1}" \
  access_key="${S3_ACCESS_KEY:?S3_ACCESS_KEY required}" secret_key="${S3_SECRET_KEY:?S3_SECRET_KEY required}" \
  bucket_branding="${S3_BUCKET_BRANDING:-wms-branding}" bucket_labels="${S3_BUCKET_LABELS:-wms-labels}"

# Mailpit by default; when MAIL_MODE=smtp, operators overwrite this path with the real relay.
seed smtp \
  host="${SMTP_HOST:-mailpit}" port="${SMTP_PORT:-1025}" username="${SMTP_USER:-}" \
  password="${SMTP_PASSWORD:-}" from="${SMTP_FROM:-no-reply@localhost}" starttls="${SMTP_STARTTLS:-false}"

# Client secrets must match Keycloak (it imports them from the same env vars), so they are inputs, not generated.
seed oidc/web client_id="wms-web" client_secret="${WMS_WEB_CLIENT_SECRET:?WMS_WEB_CLIENT_SECRET required}"
seed oidc/worker client_id="wms-worker" client_secret="${WMS_WORKER_CLIENT_SECRET:?WMS_WORKER_CLIENT_SECRET required}"
# read-only user directory for e-mail recipients (keycloak-config creates the client with this secret)
seed oidc/notification client_id="wms-notification" \
  client_secret="${WMS_NOTIFICATION_CLIENT_SECRET:?WMS_NOTIFICATION_CLIENT_SECRET required}"

seed app \
  qr_signing_key="$(rand)" session_secret="$(rand)" data_encryption_key="$(rand)"

log "done"
