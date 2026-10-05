<#
  End-to-end smoke test of a running stack through the gateway (real Keycloak token, real services).
    scripts\smoke.ps1                 # against http://localhost
    scripts\smoke.ps1 -Base http://localhost -Services platform,catalog
  Exits non-zero if anything is wrong.
#>
param(
    [string]$Base = 'http://localhost',
    [string[]]$Services = @('platform', 'catalog', 'inventory', 'workflow', 'qr', 'notification'),
    [string]$EnvFile = (Join-Path (Split-Path -Parent $PSScriptRoot) '.env')
)

$ErrorActionPreference = 'Stop'
$failures = 0
function Check($name, [bool]$ok, $detail = '') {
    if ($ok) { Write-Host "  ok   $name" -ForegroundColor Green }
    else { Write-Host "  FAIL $name $detail" -ForegroundColor Red; $script:failures++ }
}
function StatusOf([scriptblock]$call) {
    try { & $call | Out-Null; return 200 } catch { return [int]$_.Exception.Response.StatusCode }
}

$secret = (Get-Content $EnvFile | Where-Object { $_ -match '^WMS_WORKER_CLIENT_SECRET=' }) -replace '^[^=]+=', ''
$token = (Invoke-RestMethod -Method Post "$Base/auth/realms/wms/protocol/openid-connect/token" -Body @{
        grant_type = 'client_credentials'; client_id = 'wms-worker'; client_secret = $secret
    }).access_token
Check 'obtained a Keycloak token' ([bool]$token)
$auth = @{ Authorization = "Bearer $token" }

foreach ($svc in $Services) {
    Write-Host "== $svc"
    $url = "$Base/api/$svc/v1"
    if ($svc -eq 'platform') {
        $me = Invoke-RestMethod "$url/me" -Headers $auth
        Check 'GET /me with token' ($me.roles -contains 'service_worker')
        $boot = Invoke-RestMethod "$url/bootstrap"
        Check 'GET /bootstrap is public and has a product name' ([bool]$boot.branding.product_name)
    }
    else {
        $info = Invoke-RestMethod "$url/info" -Headers $auth
        Check 'GET /info with token' ($info.service -eq $svc)
    }
    $probe = if ($svc -eq 'platform') { "$url/me" } else { "$url/info" }
    Check 'no token -> 401' ((StatusOf { Invoke-RestMethod $probe }) -eq 401)
    Check 'garbage token -> 401' ((StatusOf { Invoke-RestMethod $probe -Headers @{ Authorization = 'Bearer a.b.c' } }) -eq 401)
    Check 'OpenAPI published' ((StatusOf { Invoke-RestMethod "$url/openapi.json" }) -eq 200)
}

Write-Host '== gateway exposure'
Check '/healthz not routed' ((StatusOf { Invoke-WebRequest -UseBasicParsing "$Base/healthz" }) -eq 404)
Check '/api/<svc>/v1/../../readyz not routed' ((StatusOf { Invoke-WebRequest -UseBasicParsing "$Base/api/platform/v1/../../readyz" }) -eq 404)
Check 'Keycloak admin console not routed' ((StatusOf { Invoke-WebRequest -UseBasicParsing "$Base/auth/admin/master/console/" }) -eq 404)
Check 'Keycloak master realm not routed' ((StatusOf { Invoke-WebRequest -UseBasicParsing "$Base/auth/realms/master" }) -eq 404)

if ($failures) { Write-Host "$failures check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'Smoke test passed' -ForegroundColor Green
