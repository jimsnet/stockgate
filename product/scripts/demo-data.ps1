<#
  NON-PROD ONLY. Loads demo data into the running dev stack (scripts/seed_demo.py, through the public APIs).
    scripts\demo-data.ps1              # load into a tenant that has no items or suppliers yet
    scripts\demo-data.ps1 -Reset       # first wipe master data, stock and documents (asks; -Yes skips the question)
    scripts\demo-data.ps1 -AllowProd   # this run only: skip the dev/test check
  -Reset empties the catalog, inventory, workflow, commerce, qr and notification schemas (not their migration state),
  deletes their Kafka topics and every consumer group's offsets, and recreates the topics. It keeps the
  Keycloak users and the platform settings (branding, themes, language and time zone).
  Sign-in uses the dev users (DEV_USER_PASSWORD in .env, or already set in the environment) and the
  dev-only Keycloak client wms-dev-cli, which the keycloak-seed job of docker-compose.dev.yml creates
  (this script runs it first).
#>
param(
    [switch]$Reset,
    [switch]$Yes,
    [switch]$AllowProd,
    [string]$EnvFile = (Join-Path (Split-Path -Parent $PSScriptRoot) '.env')
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
function EnvValue([string]$name) { (Get-Content $EnvFile | Where-Object { $_ -match "^$name=" }) -replace '^[^=]+=', '' }

$envName = EnvValue 'WMS_ENV'
if ($envName -and $envName -notin @('dev', 'test')) {
    if (-not $AllowProd) { throw "Refusing to touch a '$envName' stack: demo data is for dev stacks only. Pass -AllowProd to run this once anyway." }
    Write-Warning "WMS_ENV is '$envName'; continuing because -AllowProd was set."
}

# Compose interpolates ${DEV_USER_PASSWORD} from docker-compose.dev.yml on every command.
# A prod env file usually omits it; export it here so Compose does not substitute a blank value.
if (-not $env:DEV_USER_PASSWORD) { $env:DEV_USER_PASSWORD = EnvValue 'DEV_USER_PASSWORD' }
if (-not $env:DEV_USER_PASSWORD) { throw "DEV_USER_PASSWORD is not set. Add it to the env file, or set it in the environment for this run." }

$base = @('compose', '--env-file', $EnvFile, '-f', 'infra/docker/docker-compose.yml', '-f', 'infra/docker/docker-compose.dev.yml')
function Compose {
    # docker writes progress to stderr; with ErrorActionPreference=Stop Windows PowerShell would treat it as an error
    $ErrorActionPreference = 'Continue'
    $stdin = @($input)
    if ($stdin.Count) { $stdin | & docker @base @args 2>&1 | ForEach-Object { "$_" } }
    else { & docker @base @args 2>&1 | ForEach-Object { "$_" } }
    if ($LASTEXITCODE) { throw "docker compose $($args -join ' ') failed ($LASTEXITCODE)" }
}

Push-Location $root
try {
    if ($Reset) {
        if (-not $Yes) {
            $answer = Read-Host 'This deletes all items, suppliers, locations, stock and documents of every tenant. Type RESET to continue'
            if ($answer -cne 'RESET') { Write-Host 'Nothing changed.'; return }
        }
        $consumers = @('svc-platform', 'svc-catalog', 'svc-inventory', 'svc-workflow', 'svc-commerce', 'svc-qr', 'svc-notification', 'worker')
        Write-Host '== stopping the services'
        Compose stop @consumers

        Write-Host '== emptying the schemas'
        $pgUser = EnvValue 'POSTGRES_USER'
        $sql = @'
DO $$
DECLARE tables text;
BEGIN
  SELECT string_agg(format('%I.%I', schemaname, tablename), ', ') INTO tables FROM pg_tables
   WHERE schemaname IN ('catalog', 'inventory', 'workflow', 'commerce', 'qr', 'notification') AND tablename <> 'alembic_version';
  EXECUTE 'TRUNCATE ' || tables || ' CASCADE';
END $$;
'@
        $sql | Compose exec -T postgres psql -U $pgUser -d wms -v ON_ERROR_STOP=1 -q

        Write-Host '== recreating the Kafka topics'
        # Catalog events are compacted (they rebuild the other services' copies), so old records must go too.
        $kafka = @'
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
'@
        ($kafka -replace "`r", '') | Compose exec -T kafka sh -s
        Compose run --rm --no-deps kafka-init

        Write-Host '== starting the services'
        Compose start @consumers
    }

    Write-Host '== dev Keycloak client'
    Compose run --rm --no-deps keycloak-seed

    Write-Host '== loading demo data'
    # A production gateway redirects port 80 to HTTPS. Dial the TLS port inside the network and send the
    # public host, so the token issuer matches what the services allow.
    $publicWeb = EnvValue 'PUBLIC_WEB_URL'
    $seedHost = ((EnvValue 'SEED_HOSTS') -split ',')[0]
    if (-not $seedHost) { $seedHost = 'localhost' }
    $seedBase = 'http://gateway'
    $seedArgs = @('--profile', 'tools', 'run', '--rm', '-T', '--no-deps', '--entrypoint', 'python', '-e', 'SEED_PASSWORD', '-e', "SEED_BASE=$seedBase", '-e', "SEED_HOST=$seedHost")
    if ($publicWeb -like 'https://*') {
        $seedBase = 'https://gateway'
        $tlsDir = EnvValue 'TLS_DIR'
        if (-not $tlsDir) { $tlsDir = '../../data/tls' }
        if (-not [System.IO.Path]::IsPathRooted($tlsDir)) { $tlsDir = Join-Path $root "infra/docker/$tlsDir" }
        $cert = Join-Path (Resolve-Path $tlsDir) 'tls.crt'
        if (-not (Test-Path $cert)) { throw "TLS certificate not found: $cert" }
        $rootFull = (Resolve-Path $root).Path
        if (-not $cert.StartsWith($rootFull)) { throw "TLS certificate $cert is outside the project, so the tools container cannot read it." }
        $seedCa = '/work/' + $cert.Substring($rootFull.Length).TrimStart('\').Replace('\', '/')
        $seedArgs = @('--profile', 'tools', 'run', '--rm', '-T', '--no-deps', '--entrypoint', 'python', '-e', 'SEED_PASSWORD', '-e', "SEED_BASE=$seedBase", '-e', "SEED_HOST=$seedHost", '-e', "SEED_CA=$seedCa")
    }
    $env:SEED_PASSWORD = $env:DEV_USER_PASSWORD
    try { Compose @seedArgs tools scripts/seed_demo.py }
    finally { Remove-Item Env:SEED_PASSWORD -ErrorAction SilentlyContinue }
} finally { Pop-Location }
