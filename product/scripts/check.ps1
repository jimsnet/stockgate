<#
  Run format/lint/types/tests for Python projects in the pinned toolbox container (no local Python needed).
    scripts\check.ps1 packages/wms-common services/svc-platform
  With no arguments every project under packages/ and services/ is checked, plus the web app (apps/web).
#>
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Projects)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$all = -not $Projects
if ($all) {
    $Projects = Get-ChildItem packages, services -Directory | ForEach-Object { "$($_.Parent.Name)/$($_.Name)" }
}

$failed = @()
foreach ($project in ($Projects | Where-Object { $_ -ne 'apps/web' })) {
    Write-Host "=== $project" -ForegroundColor Cyan
    cmd /c "docker compose --env-file .env -f infra/docker/docker-compose.yml --profile tools run --rm -T tools sh scripts/check.sh $project 2>&1"
    if ($LASTEXITCODE -ne 0) { $failed += $project }
}
# The web app has its own toolchain (Node); it is part of "all" and can be named as apps/web.
$runWeb = ($Projects -contains 'apps/web') -or $all
if ($runWeb) {
    Write-Host '=== apps/web' -ForegroundColor Cyan
    & "$PSScriptRoot\web.ps1" run check
    if ($LASTEXITCODE -ne 0) { $failed += 'apps/web' }
}
if ($failed) { Write-Host "FAILED: $($failed -join ', ')" -ForegroundColor Red; exit 1 }
Write-Host 'All checks passed' -ForegroundColor Green
