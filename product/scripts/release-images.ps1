<#
  Build every application image and save it as a compressed tarball for offline distribution (P1-Q04).
    scripts\release-images.ps1 -Version 0.1.0
  Output: ..\release\images\<image>-<version>.tar.gz plus SHA256SUMS. Load on the target with
    scripts/load-images.sh   (Linux server)   or   docker load -i <file>
  Infrastructure images (postgres, kafka, keycloak, ...) are pulled from their registries; list them with -IncludeInfra
  to bundle those too for air-gapped servers.
#>
param(
    [Parameter(Mandatory)][ValidatePattern('^\d+\.\d+\.\d+([-+][0-9A-Za-z.-]+)?$')][string]$Version,
    [switch]$IncludeInfra,
    [string]$EnvFile = (Join-Path (Split-Path -Parent $PSScriptRoot) '.env')
)

$ErrorActionPreference = 'Stop'
$product = Split-Path -Parent $PSScriptRoot
$out = Join-Path (Split-Path -Parent $product) 'release\images'
New-Item -ItemType Directory -Force $out | Out-Null
Set-Location $product
$env:WMS_VERSION = $Version

Write-Host "== building application images $Version" -ForegroundColor Cyan
cmd /c "docker compose --env-file `"$EnvFile`" -f infra/docker/docker-compose.yml build svc-platform svc-catalog svc-inventory svc-workflow svc-commerce svc-qr svc-notification worker web 2>&1"
if ($LASTEXITCODE -ne 0) { throw 'image build failed' }

Write-Host '== checking code protection (ADR-017)' -ForegroundColor Cyan
& (Join-Path $PSScriptRoot 'verify-image-protection.ps1') -Version $Version
if ($LASTEXITCODE -ne 0) { throw 'an image contains readable source; not releasing' }

$images = @('svc-platform', 'svc-catalog', 'svc-inventory', 'svc-workflow', 'svc-commerce', 'svc-qr', 'svc-notification', 'worker', 'web') |
    ForEach-Object { @{ Name = $_; Ref = "wms/${_}:$Version" } }
if ($IncludeInfra) {
    $infra = cmd /c "docker compose --env-file `"$EnvFile`" -f infra/docker/docker-compose.yml config --images 2>&1" |
        Where-Object { $_ -and $_ -notlike 'wms/*' } | Sort-Object -Unique
    foreach ($ref in $infra) { $images += @{ Name = ($ref -replace '[/:]', '_'); Ref = $ref } }
}

$sums = @()
foreach ($image in $images) {
    $file = Join-Path $out "$($image.Name)-$Version.tar.gz"
    $tar = [IO.Path]::ChangeExtension($file, $null).TrimEnd('.') + '.tar'
    Write-Host "== saving $($image.Ref)" -ForegroundColor Cyan
    if ($IncludeInfra -and $image.Ref -notlike 'wms/*') { docker pull $image.Ref | Out-Null }
    docker save -o $tar $image.Ref
    if ($LASTEXITCODE -ne 0) { throw "docker save failed for $($image.Ref)" }
    $in = [IO.File]::OpenRead($tar)
    $gz = New-Object IO.Compression.GZipStream([IO.File]::Create($file), [IO.Compression.CompressionLevel]::Optimal)
    try { $in.CopyTo($gz) } finally { $gz.Dispose(); $in.Dispose() }
    Remove-Item $tar
    $hash = (Get-FileHash $file -Algorithm SHA256).Hash.ToLower()
    $sums += "$hash  $(Split-Path -Leaf $file)"
}
[IO.File]::WriteAllText((Join-Path $out 'SHA256SUMS'), (($sums -join "`n") + "`n"))
Write-Host "Saved $($images.Count) images to $out" -ForegroundColor Green
