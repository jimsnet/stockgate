#!/bin/sh
# Production preflight (one-shot, first dependency of every infrastructure service in docker-compose.prod.yml).
# Fails with a list of every problem found, so nothing starts on dev defaults or without a certificate.
set -u

fail=0
bad() { echo "preflight: $*" >&2; fail=1; }
lower() { printf '%s' "$1" | tr 'A-Z' 'a-z'; }

[ "${WMS_ENV:-dev}" != "dev" ] || bad "WMS_ENV is 'dev'. Use a production value (for example 'prod'); it names the OpenBao path secret/wms/<env>."

for name in POSTGRES_PASSWORD KEYCLOAK_DB_PASSWORD KEYCLOAK_ADMIN_PASSWORD S3_SECRET_KEY WMS_WEB_CLIENT_SECRET WMS_WORKER_CLIENT_SECRET WMS_NOTIFICATION_CLIENT_SECRET GRAFANA_ADMIN_PASSWORD; do
  eval "value=\${$name:-}"
  if [ "${#value}" -lt 16 ]; then
    bad "$name must be set and at least 16 characters long"
  else
    case "$(lower "$value")" in
      *dev-only*|*change-me*|*change_me*|*changeme*|*password*) bad "$name still looks like a placeholder; generate one (scripts/init-env.sh)" ;;
    esac
  fi
done

case "${PUBLIC_WEB_URL:-}" in https://*) ;; *) bad "PUBLIC_WEB_URL must start with https://" ;; esac
case "${KEYCLOAK_URL:-}" in https://*) ;; *) bad "KEYCLOAK_URL must start with https://" ;; esac
[ -n "${PUBLIC_ORIGINS:-}" ] || bad "PUBLIC_ORIGINS must be set (https://<host>)"
for origin in $(printf '%s' "${PUBLIC_ORIGINS:-}" | tr ',' ' '); do
  case "$origin" in https://*) ;; *) bad "PUBLIC_ORIGINS entry '$origin' must be https://" ;; esac
done
[ -n "${SEED_HOSTS:-}" ] || bad "SEED_HOSTS must list the public host name(s)"
[ -n "${OIDC_ALLOWED_ISSUERS:-}" ] || bad "OIDC_ALLOWED_ISSUERS must be set"
for issuer in $(printf '%s' "${OIDC_ALLOWED_ISSUERS:-}" | tr ',' ' '); do
  case "$issuer" in https://*) ;; *) bad "OIDC_ALLOWED_ISSUERS entry '$issuer' must be https://" ;; esac
done

[ "${BAO_KEY_THRESHOLD:-1}" -ge 2 ] 2>/dev/null || bad "BAO_KEY_THRESHOLD must be at least 2 in production"
[ "${BAO_KEY_SHARES:-1}" -ge "${BAO_KEY_THRESHOLD:-1}" ] 2>/dev/null || bad "BAO_KEY_SHARES must be >= BAO_KEY_THRESHOLD"

if [ "${MAIL_MODE:-mailpit}" = "smtp" ]; then
  case "${SMTP_HOST:-}" in ''|mailpit) bad "MAIL_MODE=smtp needs SMTP_HOST (the relay) for the first OpenBao bootstrap" ;; esac
fi

[ -s /certs/tls.crt ] || bad "TLS certificate missing: put tls.crt (full chain) in TLS_DIR (default product/data/tls); scripts/tls-selfsigned.sh makes a test one"
[ -s /certs/tls.key ] || bad "TLS private key missing: put tls.key in TLS_DIR"

if [ "$fail" -ne 0 ]; then
  echo "preflight: FAILED. Nothing was started." >&2
  exit 1
fi
echo "preflight: ok"
