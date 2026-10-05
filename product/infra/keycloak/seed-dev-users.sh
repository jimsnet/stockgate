#!/bin/sh
# NON-PROD ONLY. Seeds one demo user per role into realm "wms" with a temporary password
# (Keycloak forces a change at first login). Idempotent. Wired only in docker-compose.dev.yml.
set -eu

KC=/opt/keycloak/bin/kcadm.sh
REALM="${KEYCLOAK_REALM:-wms}"
TENANT="${DEFAULT_TENANT_ID:?DEFAULT_TENANT_ID required}"
PASSWORD="${DEV_USER_PASSWORD:?DEV_USER_PASSWORD required}"

log() { echo "[keycloak-seed] $*"; }

i=0
until $KC config credentials --server http://keycloak:8080/auth --realm master \
  --user "$KEYCLOAK_ADMIN" --password "$KEYCLOAK_ADMIN_PASSWORD" >/dev/null 2>&1; do
  i=$((i + 1)); [ "$i" -gt 60 ] && { log "cannot log in to Keycloak admin"; exit 1; }
  sleep 2
done

seed_user() { # username first last role
  username="$1"; first="$2"; last="$3"; role="$4"
  if [ -n "$($KC get users -r "$REALM" -q "username=$username" -q exact=true --fields id --format csv --noquotes)" ]; then
    log "user $username exists"
    return
  fi
  $KC create users -r "$REALM" \
    -s "username=$username" -s "email=$username" -s "firstName=$first" -s "lastName=$last" \
    -s enabled=true -s emailVerified=true \
    -s "attributes.tenant_id=$TENANT" -s 'attributes.facility_scopes=["*"]' >/dev/null
  $KC set-password -r "$REALM" --username "$username" --new-password "$PASSWORD" --temporary
  $KC add-roles -r "$REALM" --uusername "$username" --rolename "$role"
  log "created $username ($role)"
}

seed_user admin@example.com      Demo Admin      tenant_admin
seed_user supervisor@example.com Demo Supervisor supervisor
seed_user qc@example.com         Demo Inspector  quality_inspector
seed_user operator@example.com   Demo Operator   operator
seed_user viewer@example.com     Demo Viewer     viewer

log "done (users must change the temporary password at first login)"
