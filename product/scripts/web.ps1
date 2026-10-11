<#
  Run npm commands for the web app in the pinned Node container (no local Node needed).
    scripts\web.ps1 ci                 install exactly what package-lock.json says
    scripts\web.ps1 install            install / update package-lock.json
    scripts\web.ps1 run check          lint + typecheck + unit tests
    scripts\web.ps1 run build          production build
    scripts\web.ps1 run test -- src/lib/theme.test.ts
#>
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$NpmArgs)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not $NpmArgs) { $NpmArgs = @('run', 'check') }
$quoted = ($NpmArgs | ForEach-Object { if ($_ -match '\s') { "'$_'" } else { $_ } }) -join ' '
cmd /c "docker compose --env-file .env -f infra/docker/docker-compose.yml --profile node-tools run --rm -T node-tools npm $quoted 2>&1"
exit $LASTEXITCODE
