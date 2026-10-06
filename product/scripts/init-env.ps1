<#
  Windows wrapper for scripts/init-env.sh (runs it in a throw-away container; nothing needs installing).
    scripts\init-env.ps1 dev
    scripts\init-env.ps1 prod -HostName localhost
#>
param(
    [Parameter(Mandatory, Position = 0)][ValidateSet('dev', 'prod')][string]$Profile,
    [string]$HostName = '',
    [switch]$Force
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$args2 = @($Profile)
if ($HostName) { $args2 += @('--host', $HostName) }
if ($Force) { $args2 += '--force' }
docker run --rm -v "${root}:/w" -w /w alpine:3 sh scripts/init-env.sh @args2
if ($LASTEXITCODE -ne 0) { throw 'init-env failed' }
