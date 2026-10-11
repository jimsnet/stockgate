<#
  Windows wrapper for scripts/tls-selfsigned.sh (runs openssl in a throw-away container).
    scripts\tls-selfsigned.ps1 -HostName localhost
#>
param([Parameter(Mandatory)][string]$HostName, [int]$Days = 825)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
docker run --rm -v "${root}:/w" -w /w --entrypoint sh alpine/openssl scripts/tls-selfsigned.sh --host $HostName --days $Days
if ($LASTEXITCODE -ne 0) { throw 'tls-selfsigned failed' }
