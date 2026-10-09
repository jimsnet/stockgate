#!/bin/sh
# NON-PROD ONLY. Seeds one demo user per role into realm "wms" with the password DEV_USER_PASSWORD (not
# temporary: demo users sign in without a forced change). Idempotent. Wired only in docker-compose.dev.yml.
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
  id="$($KC get users -r "$REALM" -q "username=$username" -q exact=true --fields id --format csv --noquotes)"
  if [ -n "$id" ]; then
    # users seeded before the password became permanent still have the forced change pending
    $KC update "users/$id" -r "$REALM" -s 'requiredActions=[]'
    log "user $username exists"
    return
  fi
  $KC create users -r "$REALM" \
    -s "username=$username" -s "email=$username" -s "firstName=$first" -s "lastName=$last" \
    -s enabled=true -s emailVerified=true \
    -s "attributes.tenant_id=$TENANT" -s 'attributes.facility_scopes=["*"]' >/dev/null
  $KC set-password -r "$REALM" --username "$username" --new-password "$PASSWORD"
  $KC add-roles -r "$REALM" --uusername "$username" --rolename "$role"
  log "created $username ($role)"
}

seed_user admin@example.com      Demo Admin      tenant_admin
seed_user supervisor@example.com Demo Supervisor supervisor
seed_user qc@example.com         Demo Inspector  quality_inspector
seed_user operator@example.com   Demo Operator   operator
seed_user viewer@example.com     Demo Viewer     viewer
seed_user purchasing@example.com Demo Buyer      purchasing
seed_user sales@example.com      Demo Seller     sales
seed_user accounts@example.com   Demo Accountant accounts

# Public client with the password grant, for scripts/demo-data.ps1 (signs in as the demo users to load demo
# data through the APIs). Same claims as wms-web. Dev only: production never runs this script.
if [ -z "$($KC get clients -r "$REALM" -q clientId=wms-dev-cli --fields id --format csv --noquotes)" ]; then
  $KC create clients -r "$REALM" -f - >/dev/null <<'JSON'
{
  "clientId": "wms-dev-cli",
  "name": "Dev scripts (non-prod)",
  "enabled": true,
  "protocol": "openid-connect",
  "publicClient": true,
  "standardFlowEnabled": false,
  "implicitFlowEnabled": false,
  "directAccessGrantsEnabled": true,
  "serviceAccountsEnabled": false,
  "protocolMappers": [
    {"name": "tenant_id", "protocol": "openid-connect", "protocolMapper": "oidc-usermodel-attribute-mapper",
     "config": {"user.attribute": "tenant_id", "claim.name": "tenant_id", "jsonType.label": "String",
                "access.token.claim": "true", "id.token.claim": "false", "userinfo.claim": "false"}},
    {"name": "facility_scopes", "protocol": "openid-connect", "protocolMapper": "oidc-usermodel-attribute-mapper",
     "config": {"user.attribute": "facility_scopes", "claim.name": "facility_scopes", "jsonType.label": "String",
                "multivalued": "true", "access.token.claim": "true", "id.token.claim": "false", "userinfo.claim": "false"}},
    {"name": "roles", "protocol": "openid-connect", "protocolMapper": "oidc-usermodel-realm-role-mapper",
     "config": {"claim.name": "roles", "jsonType.label": "String", "multivalued": "true",
                "access.token.claim": "true", "id.token.claim": "false", "userinfo.claim": "false"}},
    {"name": "wms-api-audience", "protocol": "openid-connect", "protocolMapper": "oidc-audience-mapper",
     "config": {"included.client.audience": "wms-api", "access.token.claim": "true", "id.token.claim": "false"}}
  ]
}
JSON
  log "created client wms-dev-cli"
else
  log "client wms-dev-cli exists"
fi

log "done"
