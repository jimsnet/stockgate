#!/bin/sh
# Smoke test: every AppRole can log in and can read only the secret paths its policy allows.
# A service may read ONLY its own db/<svc> credentials; db-bootstrap may read all db/*.
# Run:  docker run --rm --network wms_backend -v wms_openbao-approle:/approle \
#         -v <repo>/product/infra/openbao/bootstrap:/bootstrap:ro --entrypoint /bin/sh openbao/openbao:2.1.0 /bootstrap/verify.sh
set -eu

BAO_ADDR="${BAO_ADDR:-http://openbao:8200}"; export BAO_ADDR
ENVN="${WMS_ENV:-dev}"
APPROLE_DIR="${APPROLE_DIR:-/approle}"
DB_SERVICES="platform catalog inventory workflow commerce qr notification worker"
fail=0

# non-db paths each identity may read
allowed_other() {
  case "$1" in
    platform)     echo "s3 app" ;;
    catalog)      echo "app" ;;
    inventory)    echo "app" ;;
    workflow)     echo "app" ;;
    commerce)     echo "app" ;;
    qr)           echo "s3 app" ;;
    notification) echo "smtp oidc/notification app" ;;
    worker)       echo "smtp oidc/worker app" ;;
    web)          echo "oidc/web app" ;;
    db-bootstrap) echo "" ;;
  esac
}

can_read() { # token path -> allowed|denied
  out="$(BAO_TOKEN="$1" bao kv get "secret/wms/$ENVN/$2" 2>&1 || true)"
  if echo "$out" | grep -q "permission denied"; then echo denied; else echo allowed; fi
}

check() { # identity token path want
  got="$(can_read "$2" "$3")"
  if [ "$got" = "$4" ]; then mark="ok  "; else mark="FAIL"; fail=1; fi
  echo "$mark $1 -> $3: $got (expected $4)"
}

for id in $DB_SERVICES web db-bootstrap; do
  tok="$(bao write -field=token auth/approle/login \
    role_id="$(cat "$APPROLE_DIR/$id/role_id")" secret_id="$(cat "$APPROLE_DIR/$id/secret_id")")"
  others=" $(allowed_other "$id") "

  for p in s3 smtp oidc/web oidc/worker oidc/notification app; do
    case "$others" in *" $p "*) want=allowed ;; *) want=denied ;; esac
    check "$id" "$tok" "$p" "$want"
  done

  for s in $DB_SERVICES; do
    if [ "$id" = "$s" ] || [ "$id" = "db-bootstrap" ]; then want=allowed; else want=denied; fi
    check "$id" "$tok" "db/$s" "$want"
  done
done

[ "$fail" -eq 0 ] && echo "ALL OK" || { echo "FAILURES"; exit 1; }
