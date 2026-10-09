#!/bin/sh
# Keeps the redirect URIs of the web client (wms-web) in line with PUBLIC_ORIGINS on every start.
# The realm import only runs once, so without this a deployment on another host name would fail with
# "Invalid parameter: redirect_uri". Idempotent. Runs as the one-shot `keycloak-config` Compose service.
#   PUBLIC_ORIGINS=https://stockgate.flagestrator.com            (comma separated scheme://host[:port], no path)
set -eu

KC=/opt/keycloak/bin/kcadm.sh
REALM="${KEYCLOAK_REALM:-wms}"
ORIGINS="${PUBLIC_ORIGINS:?PUBLIC_ORIGINS required}"
log() { echo "[keycloak-config] $*"; }

uris=""; origins=""; logout=""
for origin in $(printf '%s' "$ORIGINS" | tr ',' ' '); do
  case "$origin" in
    http://*|https://*) ;;
    *) log "invalid origin '$origin' (needs http:// or https://)"; exit 1 ;;
  esac
  case "${origin#*://}" in
    ''|*[!A-Za-z0-9.:-]*) log "invalid origin '$origin' (scheme://host[:port] only)"; exit 1 ;;
  esac
  uris="${uris:+$uris,}\"$origin/*\""
  origins="${origins:+$origins,}\"$origin\""
  logout="${logout:+$logout##}$origin/*"
done

i=0
until $KC config credentials --server http://keycloak:8080/auth --realm master \
  --user "$KEYCLOAK_ADMIN" --password "$KEYCLOAK_ADMIN_PASSWORD" >/dev/null 2>&1; do
  i=$((i + 1)); [ "$i" -gt 60 ] && { log "cannot log in to Keycloak admin"; exit 1; }
  sleep 2
done

id="$($KC get clients -r "$REALM" -q clientId=wms-web --fields id --format csv --noquotes)"
[ -n "$id" ] || { log "client wms-web not found in realm $REALM"; exit 1; }
$KC update "clients/$id" -r "$REALM" \
  -s "redirectUris=[$uris]" -s "webOrigins=[$origins]" \
  -s "attributes.\"post.logout.redirect.uris\"=$logout"
log "wms-web redirect URIs set for: $ORIGINS"

# Realm roles added after the first import (the import never runs again on an existing realm).
ensure_role() { # name description
  if $KC get "roles/$1" -r "$REALM" >/dev/null 2>&1; then return; fi
  $KC create roles -r "$REALM" -s "name=$1" -s "description=$2" >/dev/null
  log "created realm role $1"
}
ensure_role purchasing "Raise and send purchase orders; enter supplier bills"
ensure_role sales "Take customer orders, start fulfilment and dispatch"
ensure_role accounts "Supplier bills, sales invoices, payments and tax exports"
