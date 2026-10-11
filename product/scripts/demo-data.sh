#!/bin/sh
# NON-PROD ONLY. Loads demo data into the running dev stack (scripts/seed_demo.py, through the public APIs).
#   scripts/demo-data.sh                 # load into a tenant that has no items or suppliers yet
#   scripts/demo-data.sh --reset         # first wipe master data, stock and documents (asks; --yes skips the question)
# --reset empties the catalog, inventory, workflow, commerce, qr and notification schemas (not their migration state),
# deletes their Kafka topics and every consumer group's offsets, and recreates the topics. It keeps the
# Keycloak users and the platform settings (branding, themes, language and time zone).
# Sign-in uses the dev users (DEV_USER_PASSWORD in .env, or already exported in the environment) and the
# dev-only Keycloak client wms-dev-cli, which the keycloak-seed job of docker-compose.dev.yml creates
# (this script runs it first).
# Options: --reset   --yes   --allow-prod   --env-file FILE (default product/.env)
# --allow-prod skips the dev/test check for this run only.
set -eu

reset=0
yes=0
allow_prod=0
root="$(cd "$(dirname "$0")/.." && pwd)"
envfile="$root/.env"

while [ "$#" -gt 0 ]; do
  case "$1" in
    --reset) reset=1; shift ;;
    --yes) yes=1; shift ;;
    --allow-prod) allow_prod=1; shift ;;
    --env-file)
      [ "$#" -ge 2 ] || { echo "missing value for --env-file" >&2; exit 2; }
      envfile="$2"; shift 2 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

envvalue() {
  sed -n "s/^$1=//p" "$envfile" | head -n 1
}

envname="$(envvalue WMS_ENV)"
case "$envname" in
  ""|dev|test) ;;
  *)
    if [ "$allow_prod" -ne 1 ]; then
      echo "Refusing to touch a '$envname' stack: demo data is for dev stacks only. Pass --allow-prod to run this once anyway." >&2
      exit 1
    fi
    echo "Warning: WMS_ENV is '$envname'; continuing because --allow-prod was set." >&2
    ;;
esac

# Compose interpolates ${DEV_USER_PASSWORD} from docker-compose.dev.yml on every command.
# A prod env file usually omits it; export it here so Compose does not substitute a blank value.
if [ -z "${DEV_USER_PASSWORD:-}" ]; then
  DEV_USER_PASSWORD="$(envvalue DEV_USER_PASSWORD)"
fi
if [ -z "$DEV_USER_PASSWORD" ]; then
  echo "DEV_USER_PASSWORD is not set. Add it to $envfile, or export it for this run." >&2
  exit 1
fi
export DEV_USER_PASSWORD

compose() {
  docker compose --env-file "$envfile" \
    -f "$root/infra/docker/docker-compose.yml" \
    -f "$root/infra/docker/docker-compose.dev.yml" \
    "$@"
}

cd "$root"

if [ "$reset" -eq 1 ]; then
  if [ "$yes" -ne 1 ]; then
    printf 'This deletes all items, suppliers, locations, stock and documents of every tenant. Type RESET to continue: '
    read -r answer
    if [ "$answer" != "RESET" ]; then
      echo 'Nothing changed.'
      exit 0
    fi
  fi

  echo '== stopping the services'
  compose stop svc-platform svc-catalog svc-inventory svc-workflow svc-commerce svc-qr svc-notification worker

  echo '== emptying the schemas'
  pguser="$(envvalue POSTGRES_USER)"
  compose exec -T postgres psql -U "$pguser" -d wms -v ON_ERROR_STOP=1 -q <<'SQL'
DO $$
DECLARE tables text;
BEGIN
  SELECT string_agg(format('%I.%I', schemaname, tablename), ', ') INTO tables FROM pg_tables
   WHERE schemaname IN ('catalog', 'inventory', 'workflow', 'commerce', 'qr', 'notification') AND tablename <> 'alembic_version';
  EXECUTE 'TRUNCATE ' || tables || ' CASCADE';
END $$;
SQL

  echo '== recreating the Kafka topics'
  # Catalog events are compacted (they rebuild the other services' copies), so old records must go too.
  compose exec -T kafka sh -s <<'KAFKA'
set -e
B=kafka:9092; K=/opt/kafka/bin
for g in $($K/kafka-consumer-groups.sh --bootstrap-server $B --list); do
  $K/kafka-consumer-groups.sh --bootstrap-server $B --delete --group "$g" >/dev/null
done
TOPICS="wms.catalog.events wms.inventory.events wms.workflow.events wms.commerce.events wms.commerce.commands wms.qr.events wms.notification.commands wms.dead-letter"
for t in $TOPICS; do $K/kafka-topics.sh --bootstrap-server $B --delete --if-exists --topic "$t"; done
for i in $(seq 1 60); do
  left=0
  for t in $TOPICS; do $K/kafka-topics.sh --bootstrap-server $B --list | grep -qx "$t" && left=1; done
  [ "$left" = 0 ] && exit 0
  sleep 1
done
echo "topics are still being deleted" >&2; exit 1
KAFKA
  compose run --rm --no-deps kafka-init

  echo '== starting the services'
  compose start svc-platform svc-catalog svc-inventory svc-workflow svc-commerce svc-qr svc-notification worker
fi

echo '== dev Keycloak client'
compose run --rm --no-deps keycloak-seed

echo '== loading demo data'
# A production gateway redirects port 80 to HTTPS. Dial the TLS port inside the network and send the
# public host, so the token issuer matches what the services allow.
public_web="$(envvalue PUBLIC_WEB_URL)"
seed_host="$(envvalue SEED_HOSTS)"
seed_host="${seed_host%%,*}"
seed_host="${seed_host:-localhost}"
seed_base="http://gateway"
seed_ca=""
case "$public_web" in
  https://*)
    seed_base="https://gateway"
    tls_dir="$(envvalue TLS_DIR)"
    tls_dir="${tls_dir:-../../data/tls}"
    case "$tls_dir" in
      /*) ;;
      *) tls_dir="$root/infra/docker/$tls_dir" ;;
    esac
    cert="$(CDPATH= cd "$tls_dir" && pwd)/tls.crt"
    [ -f "$cert" ] || { echo "TLS certificate not found: $cert" >&2; exit 1; }
    case "$cert" in
      "$root"/*) seed_ca="/work/${cert#"$root"/}" ;;
      *) echo "TLS certificate $cert is outside the project, so the tools container cannot read it." >&2; exit 1 ;;
    esac
    ;;
esac
set -- --profile tools run --rm -T --no-deps --entrypoint python \
  -e "SEED_PASSWORD=$DEV_USER_PASSWORD" \
  -e "SEED_BASE=$seed_base" \
  -e "SEED_HOST=$seed_host"
if [ -n "$seed_ca" ]; then
  set -- "$@" -e "SEED_CA=$seed_ca"
fi
compose "$@" tools scripts/seed_demo.py
