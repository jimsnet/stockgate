<#
  Verify that released images contain no readable source of our code (ADR-017).
    scripts\verify-image-protection.ps1 -Version 0.1.0          # all application images
    scripts\verify-image-protection.ps1 -Images wms/web:dev
#>
param([string]$Version = 'dev', [string[]]$Images = @())
$ErrorActionPreference = 'Stop'
if (-not $Images) { $Images = 'svc-platform', 'svc-catalog', 'svc-inventory', 'svc-workflow', 'svc-commerce', 'svc-qr', 'svc-notification', 'worker', 'web' | ForEach-Object { "wms/${_}:$Version" } }
$script = Join-Path $PSScriptRoot 'image-protection-check.sh'
$failed = 0
foreach ($image in $Images) {
    Write-Host "== $image" -ForegroundColor Cyan
    cmd /c "docker run --rm -i --entrypoint sh $image -s < `"$script`" 2>&1"
    if ($LASTEXITCODE -ne 0) { $failed++ }
}
if ($failed) { Write-Host "$failed image(s) failed the protection check" -ForegroundColor Red; exit 1 }
Write-Host 'All images pass the protection check' -ForegroundColor Green
