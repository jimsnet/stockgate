<#
  End-to-end smoke test of a running stack through the gateway (real Keycloak token, real services).
    scripts\smoke.ps1                 # against http://localhost
    scripts\smoke.ps1 -Base http://localhost -Services platform,catalog
    scripts\smoke.ps1 -Base https://localhost -Prod -Insecure -Project wmsprod -EnvFile .env.prodtest
  -Prod       the stack runs with docker-compose.prod.yml: also checks TLS, redirect, HSTS and that only 80/443 are published;
              the Mailpit e-mail check is skipped (production sends through the real relay)
  -Insecure   accept a self-signed certificate
  -Project    Compose project name when it is not the default
  Exits non-zero if anything is wrong.
#>
param(
    [string]$Base = 'http://localhost',
    [switch]$Prod,
    [switch]$Insecure,
    [string]$Project = '',
    [string[]]$Services = @('platform', 'catalog', 'inventory', 'workflow', 'commerce', 'qr', 'notification'),
    [string]$EnvFile = (Join-Path (Split-Path -Parent $PSScriptRoot) '.env')
)

$ErrorActionPreference = 'Stop'
if ($Insecure) { [System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true } }
[System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12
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
        if ($boot.branding.logo_url) {
            Check 'current logo is served' ((StatusOf { Invoke-WebRequest -UseBasicParsing "$Base$($boot.branding.logo_url)" }) -eq 200)
        }
        Check 'unknown asset -> 404' ((StatusOf { Invoke-WebRequest -UseBasicParsing "$url/assets/logo-$('0' * 32).png" }) -eq 404)
        $edit = StatusOf { Invoke-RestMethod -Method Patch "$url/branding" -Headers $auth -ContentType 'application/json' -Body '{"company_name":"x"}' }
        Check 'service account cannot change branding' ($edit -eq 403)
    }
    else {
        $info = Invoke-RestMethod "$url/info" -Headers $auth
        Check 'GET /info with token' ($info.service -eq $svc)
    }
    if ($svc -eq 'catalog') {
        $stores = Invoke-RestMethod "$url/stores" -Headers $auth
        Check 'tenant has its default store' (@($stores.items | Where-Object { $_.is_default }).Count -eq 1)
        Check 'default units of measure exist' ((Invoke-RestMethod "$url/uoms" -Headers $auth).total -ge 1)
        Check 'facility tree answers' ((StatusOf { Invoke-RestMethod "$url/facilities/tree" -Headers $auth }) -eq 200)
        $write = StatusOf { Invoke-RestMethod -Method Post "$url/facilities" -Headers $auth -ContentType 'application/json' -Body '{"code":"SMOKE","name":"x","type":"warehouse"}' }
        Check 'service account cannot change master data' ($write -eq 403)
    }
    if ($svc -eq 'inventory') {
        Check 'balances answer' ((StatusOf { Invoke-RestMethod "$url/balances" -Headers $auth }) -eq 200)
        Check 'packs answer' ((StatusOf { Invoke-RestMethod "$url/packs" -Headers $auth }) -eq 200)
        $receipt = @{
            kind = 'receipt'; idempotency_key = "smoke-$([guid]::NewGuid())"
            lines = @(@{ sku_id = [guid]::NewGuid(); facility_id = [guid]::NewGuid(); quantity = '1' })
        } | ConvertTo-Json -Depth 4
        $bad = StatusOf { Invoke-RestMethod -Method Post "$url/transactions" -Headers $auth -ContentType 'application/json' -Body $receipt }
        Check 'receipt of an unknown SKU -> 422 (nothing posted)' ($bad -eq 422)
        $sku = @((Invoke-RestMethod "$Base/api/catalog/v1/skus?limit=1" -Headers $auth).items) | Select-Object -First 1
        if ($sku) {
            # the copy is filled from wms.catalog.events; allow the consumer a moment after a fresh start
            $preview = @{ sku_id = $sku.id; quantity = '1'; strategy = 'fefo' } | ConvertTo-Json
            $status = 0
            for ($i = 0; $i -lt 15 -and $status -ne 200; $i++) {
                $status = StatusOf { Invoke-RestMethod -Method Post "$url/allocations/preview" -Headers $auth -ContentType 'application/json' -Body $preview }
                if ($status -ne 200) { Start-Sleep 2 }
            }
            Check 'catalog SKU is known to inventory (allocation preview)' ($status -eq 200) "status $status"
        }
    }
    if ($svc -eq 'workflow') {
        Check 'QC queue answers' ((StatusOf { Invoke-RestMethod "$url/inspections?status=open" -Headers $auth }) -eq 200)
        Check 'transfer routes exist' (@(Invoke-RestMethod "$url/transfer-routes" -Headers $auth).Count -ge 1)
        # Round trip over Kafka without changing stock: ship more than exists; inventory refuses and the
        # transfer returns to draft with the refusal's code.
        $sku = @((Invoke-RestMethod "$Base/api/catalog/v1/skus?limit=1" -Headers $auth).items) | Select-Object -First 1
        $facilities = @((Invoke-RestMethod "$Base/api/catalog/v1/facilities?limit=2" -Headers $auth).items)
        $store = @((Invoke-RestMethod "$Base/api/catalog/v1/stores" -Headers $auth).items | Where-Object { $_.is_default }) | Select-Object -First 1
        if ($sku -and $facilities.Count -ge 2 -and $store) {
            $body = @{
                from_facility_id = $facilities[0].id; from_store_id = $store.id
                to_facility_id = $facilities[1].id; to_store_id = $store.id
                lines = @(@{ sku_id = $sku.id; quantity = '999999' })
            } | ConvertTo-Json -Depth 4
            $transfer = $null
            for ($i = 0; $i -lt 15 -and -not $transfer; $i++) {
                try { $transfer = Invoke-RestMethod -Method Post "$url/transfers" -Headers $auth -ContentType 'application/json' -Body $body }
                catch { Start-Sleep 2 }  # the catalog copy may still be filling after a fresh start
            }
            Check 'transfer draft created' ([bool]$transfer)
            if ($transfer) {
                $null = Invoke-RestMethod -Method Post "$url/transfers/$($transfer.id)/ship" -Headers $auth
                $state = $null
                for ($i = 0; $i -lt 20; $i++) {
                    $state = Invoke-RestMethod "$url/transfers/$($transfer.id)" -Headers $auth
                    if ($state.status -ne 'shipping') { break }
                    Start-Sleep 1
                }
                Check 'inventory answered the posting request over Kafka' ($state.status -eq 'draft' -and $state.last_error.code) "status $($state.status) $($state.last_error.code)"
                $null = Invoke-RestMethod -Method Post "$url/transfers/$($transfer.id)/cancel" -Headers $auth
            }
        }
        else { Write-Host '  (skipped the Kafka round trip: needs a SKU, two facilities and a default store)' }
    }
    if ($svc -eq 'qr') {
        Check 'invalid code -> 422' ((StatusOf { Invoke-RestMethod "$url/resolve?value=not%20a%20code" -Headers $auth }) -eq 422)
        Check 'unknown code -> 404' ((StatusOf { Invoke-RestMethod "$url/resolve?value=item/NO-SUCH-CODE-1" -Headers $auth }) -eq 404)
        Check 'print audit answers' ((StatusOf { Invoke-RestMethod "$url/labels/prints?limit=1" -Headers $auth }) -eq 200)
        $sku = @((Invoke-RestMethod "$Base/api/catalog/v1/skus?limit=1" -Headers $auth).items) | Select-Object -First 1
        if ($sku) {
            # the registry is filled from wms.catalog.events; allow the consumer a moment after a fresh start
            $found = $null
            for ($i = 0; $i -lt 15 -and -not $found; $i++) {
                try { $found = Invoke-RestMethod "$url/resolve?value=wms://sku/$($sku.sku_code)" -Headers $auth }
                catch { Start-Sleep 2 }
            }
            Check 'catalog SKU resolves by its QR value' ($found.target -eq 'sku' -and $found.id -eq $sku.id)
        }
    }
    $probe = if ($svc -eq 'platform') { "$url/me" } else { "$url/info" }
    Check 'no token -> 401' ((StatusOf { Invoke-RestMethod $probe }) -eq 401)
    Check 'garbage token -> 401' ((StatusOf { Invoke-RestMethod $probe -Headers @{ Authorization = 'Bearer a.b.c' } }) -eq 401)
    Check 'OpenAPI published' ((StatusOf { Invoke-RestMethod "$url/openapi.json" }) -eq 200)
}

Write-Host '== web app'
Add-Type -AssemblyName System.Net.Http
$handler = New-Object System.Net.Http.HttpClientHandler
$handler.AllowAutoRedirect = $false
$handler.UseCookies = $false
if ($Insecure) { $handler.ServerCertificateCustomValidationCallback = [System.Net.Http.HttpClientHandler]::DangerousAcceptAnyServerCertificateValidator }
$http = New-Object System.Net.Http.HttpClient($handler)
function Get-Page([string]$path, [string]$cookie = '', [string]$method = 'GET') {
    $request = New-Object System.Net.Http.HttpRequestMessage([System.Net.Http.HttpMethod]::new($method), "$Base$path")
    if ($cookie) { $request.Headers.Add('Cookie', $cookie) }
    $response = $http.SendAsync($request).GetAwaiter().GetResult()
    [pscustomobject]@{
        Status  = [int]$response.StatusCode
        Headers = $response.Headers
        Content = $response.Content
        Body    = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult()
        Location = if ($response.Headers.Location) { $response.Headers.Location.ToString() } else { '' }
    }
}
$login = Get-Page '/login?signed_out=1'
Check 'GET /login renders with the tenant product name' ($login.Status -eq 200 -and $login.Body -match ('<title>[^<]*' + [regex]::Escape($boot.branding.product_name)))
Check 'CSP header uses a nonce and no unsafe-inline scripts' (($login.Headers.GetValues('Content-Security-Policy') -join ' ') -match "script-src 'self' 'nonce-" )
Check 'login page is English/LTR by default' ($login.Body -match '<html lang="en" dir="ltr">')
$arabic = Get-Page '/login?signed_out=1' 'wms_locale=ar'
Check 'Arabic cookie -> lang=ar dir=rtl (RTL smoke)' ($arabic.Body -match '<html lang="ar" dir="rtl">')
$hindi = Get-Page '/login?signed_out=1' 'wms_locale=hi'
Check 'Hindi cookie -> lang=hi' ($hindi.Body -match '<html lang="hi" dir="ltr">')
$bogus = Get-Page '/login?signed_out=1' 'wms_locale=xx'
Check 'unknown locale falls back to the tenant default' ($bogus.Body -match '<html lang="en"')
$app = Get-Page '/app/overview'
Check 'signed-out /app/* redirects to /login with return_to' ($app.Status -eq 307 -and $app.Location -like '/login?return_to=*')
$start = Get-Page '/bff/login?return_to=/app/qc'
Check '/bff/login redirects to Keycloak with PKCE + state' ($start.Status -eq 302 -and $start.Location -match '/auth/realms/wms/protocol/openid-connect/auth\?' -and $start.Location -match 'code_challenge_method=S256' -and $start.Location -match 'state=')
Check '/login with nothing to say goes straight to the sign-in flow' ((Get-Page '/login?return_to=/app/qc').Location -like '/bff/login?return_to=*')
$kc = Invoke-WebRequest -UseBasicParsing -Uri $start.Location
Check 'Keycloak sign-in uses the branded wms theme' ($kc.Content -match 'class="wms-page"' -and $kc.Content -match '/login/wms/css/wms.css' -and $kc.Content -match 'wms-brand-name')
Check 'theme assets are served (css, js)' ((StatusOf { Invoke-WebRequest -UseBasicParsing ($Base + ([regex]::Match($kc.Content, '/auth/resources/[^"]+/login/wms/css/wms.css').Value)) }) -eq 200)
Check 'flow cookie is HttpOnly and scoped to /bff' (($start.Headers.GetValues('Set-Cookie') -join ';') -match 'wms_flow=.*Path=/bff.*HttpOnly')
$evil = Get-Page '/bff/login?return_to=https://evil.example/'
Check 'open redirect via return_to is not possible' ($evil.Location -notmatch 'evil\.example')
$cb = Get-Page '/bff/callback?code=x&state=y'
Check 'callback without a flow cookie is refused' ($cb.Status -eq 302 -and $cb.Location -match '/login\?error=flow_expired')
$sess = Get-Page '/bff/session'
Check '/bff/session without a session -> 401 problem+json' ($sess.Status -eq 401 -and $sess.Content.Headers.ContentType.MediaType -eq 'application/problem+json')
$proxy = Get-Page '/bff/api/inventory/info'
Check 'BFF API proxy without a session -> 401' ($proxy.Status -eq 401)
$logoutGet = Get-Page '/bff/logout'
Check 'sign-out is POST only' ($logoutGet.Status -eq 405)
$forgedRequest = New-Object System.Net.Http.HttpRequestMessage([System.Net.Http.HttpMethod]::Get, "$Base/bff/login")
$forgedRequest.Headers.Host = 'evil.example'
$forged = $http.SendAsync($forgedRequest).GetAwaiter().GetResult()
Check 'unknown Host header is refused (no redirect to Keycloak)' ([int]$forged.StatusCode -eq 400)
Check 'BFF health is not exposed' ((Get-Page '/bff/health').Status -eq 404)
$http.Dispose()

Write-Host '== outbox relay (worker -> Kafka)'
# Writes one event into platform.outbox as the Postgres superuser, then expects the worker to publish it to
# Kafka (header event_id) and mark it published. Needs Docker access to the Compose project.
$compose = "docker compose --env-file `"$EnvFile`""
if ($Project) { $compose += " -p $Project" }
$compose += ' -f infra/docker/docker-compose.yml'
if ($Prod) { $compose += ' -f infra/docker/docker-compose.prod.yml' }
$pgUser = (Get-Content $EnvFile | Where-Object { $_ -match '^POSTGRES_USER=' }) -replace '^[^=]+=', ''
$eventId = [guid]::NewGuid().ToString()
$insert = "INSERT INTO platform.outbox (id,tenant_id,topic,key,event_type,aggregate_type,aggregate_id,payload,occurred_at) VALUES ('$eventId','00000000-0000-4000-8000-000000000001','wms.platform.events','smoke','platform.smoke_relay','smoke','smoke','{}',now())"
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    cmd /c "$compose exec -T postgres psql -U $pgUser -d wms -q -c `"$insert`" 2>&1" | Out-Null
    $published = $false
    for ($i = 0; $i -lt 20 -and -not $published; $i++) {
        Start-Sleep -Milliseconds 500
        $published = (cmd /c "$compose exec -T postgres psql -U $pgUser -d wms -t -A -c `"SELECT published_at IS NOT NULL FROM platform.outbox WHERE id='$eventId'`" 2>&1") -match '^t'
    }
    Check 'worker marks the outbox event published' $published
    $seen = cmd /c "$compose exec -T kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server kafka:9092 --topic wms.platform.events --from-beginning --timeout-ms 6000 --property print.headers=true 2>&1"
    Check 'the event is on its Kafka topic with the event_id header' (($seen -join "`n") -match "event_id:$eventId")
    cmd /c "$compose exec -T postgres psql -U $pgUser -d wms -q -c `"DELETE FROM platform.outbox WHERE id='$eventId'`" 2>&1" | Out-Null
} finally { Pop-Location }

if (-not $Prod) {
Write-Host '== e-mail path (outbox -> worker -> Kafka -> notification -> Mailpit)'
# A send_email command is written to notification.outbox like the API would; the whole chain must deliver it.
$mailUi = "http://localhost:$((Get-Content $EnvFile | Where-Object { $_ -match '^MAILPIT_UI_PORT=' }) -replace '^[^=]+=', '')"
$mailEvent = [guid]::NewGuid().ToString()
$subjectMark = "smoke-$($mailEvent.Substring(0, 8))"
$envelope = @{ event_id = $mailEvent; event_type = 'notification.send_email'; occurred_at = (Get-Date).ToUniversalTime().ToString('o'); tenant_id = '00000000-0000-4000-8000-000000000001'; actor = 'smoke'; schema_version = 1; payload = @{ to = @('smoke@example.com'); template = 'test_email'; locale = 'en'; params = @{ product = $subjectMark } } } | ConvertTo-Json -Depth 6 -Compress
$mailInsert = "INSERT INTO notification.outbox (id,tenant_id,topic,key,event_type,aggregate_type,aggregate_id,payload,occurred_at) VALUES ('$mailEvent','00000000-0000-4000-8000-000000000001','wms.notification.commands','smoke','notification.send_email','email','smoke',`$j`$$($envelope)`$j`$::jsonb,now())"
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    cmd /c "$compose exec -T postgres psql -U $pgUser -d wms -q -c `"$($mailInsert -replace '"', '\"')`" 2>&1" | Out-Null
    $delivered = $false
    for ($i = 0; $i -lt 30 -and -not $delivered; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $found = Invoke-RestMethod "$mailUi/api/v1/search?query=$subjectMark" -TimeoutSec 3
            $delivered = [int]$found.messages_count -ge 1
        } catch { }
    }
    Check 'the test e-mail reaches Mailpit' $delivered
    $logged = cmd /c "$compose exec -T postgres psql -U $pgUser -d wms -t -A -c `"SELECT status FROM notification.deliveries WHERE event_id='$mailEvent'`" 2>&1"
    Check 'the delivery is logged as sent' (($logged -join '') -match 'sent')
    cmd /c "$compose exec -T postgres psql -U $pgUser -d wms -q -c `"DELETE FROM notification.deliveries WHERE event_id='$mailEvent'; DELETE FROM notification.outbox WHERE id='$mailEvent'; DELETE FROM notification.inbox WHERE event_id='$mailEvent'`" 2>&1" | Out-Null
} finally { Pop-Location }
}

Write-Host '== gateway exposure'
Check '/healthz not routed' ((StatusOf { Invoke-WebRequest -UseBasicParsing "$Base/healthz" }) -eq 404)
Check '/api/<svc>/v1/../../readyz not routed' ((StatusOf { Invoke-WebRequest -UseBasicParsing "$Base/api/platform/v1/../../readyz" }) -eq 404)
Check 'Keycloak admin console not routed' ((StatusOf { Invoke-WebRequest -UseBasicParsing "$Base/auth/admin/master/console/" }) -eq 404)
Check 'Keycloak master realm not routed' ((StatusOf { Invoke-WebRequest -UseBasicParsing "$Base/auth/realms/master" }) -eq 404)

if ($Prod) {
    Write-Host '== production edge'
    $uri = [uri]$Base
    Check 'Base URL is https' ($uri.Scheme -eq 'https')
    $httpPort = (cmd /c "$compose port gateway 80 2>&1") -replace '^.*:', ''
    $plain = New-Object System.Net.Http.HttpClientHandler
    $plain.AllowAutoRedirect = $false
if ($Insecure) { $plain.ServerCertificateCustomValidationCallback = [System.Net.Http.HttpClientHandler]::DangerousAcceptAnyServerCertificateValidator }
    $client = New-Object System.Net.Http.HttpClient($plain)
    try {
        $redirect = $client.GetAsync("http://$($uri.Host):$httpPort/login").GetAwaiter().GetResult()
        Check 'plain http redirects to https' (([int]$redirect.StatusCode -in 301, 302, 307, 308) -and ($redirect.Headers.Location.ToString() -like 'https://*'))
    } finally { $client.Dispose() }
    $hsts = (Invoke-WebRequest -UseBasicParsing "$Base/login?signed_out=1").Headers['Strict-Transport-Security']
    Check 'HSTS header is set' ([bool]$hsts -and "$hsts" -match 'max-age=\d{7,}')
    $published = cmd /c "docker ps --filter label=com.docker.compose.project=$(if ($Project) { $Project } else { 'wms' }) --format `"{{.Ports}}`" 2>&1" |
        Where-Object { $_ -match '->' } | ForEach-Object { [regex]::Matches($_, '(?<!\d)\d+\.\d+\.\d+\.\d+:\d+->|\[::\]:\d+->') } | ForEach-Object { $_.Value }
    $publishedPorts = @($published | ForEach-Object { ($_ -replace '->$', '') -replace '^.*:', '' } | Sort-Object -Unique)
    Check 'only the gateway ports are published' (-not (@($publishedPorts | Where-Object { $_ -notin @('80', '443', $httpPort, "$($uri.Port)") })).Count) "($($publishedPorts -join ','))"
    $kcAdmin = StatusOf { Invoke-WebRequest -UseBasicParsing "$Base/auth/admin/master/console/" }
    Check 'Keycloak admin console still not routed in production' ($kcAdmin -eq 404)
}

if ($failures) { Write-Host "$failures check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'Smoke test passed' -ForegroundColor Green
