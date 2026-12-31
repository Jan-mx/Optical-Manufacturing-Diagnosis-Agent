#requires -Version 7.4
param([string]$Only)
. "$PSScriptRoot/common.ps1"
$PSNativeCommandUseErrorActionPreference = $false
$args = @("run", "--rm", "--no-deps")
if ($Only) { $args += @("-e", "ONLY_SCENARIO=$Only") }
$args += "eval"
$out = docker compose --project-name omda-sim --project-directory $root --env-file $envFile `
    -f (Join-Path $root 'compose.yaml') @args 2>&1 | Out-String
$out.Split("`n") | Where-Object { $_ -match '^\{"scenario|SUMMARY|^\{|^\}|^  "' }
if ($LASTEXITCODE) { exit $LASTEXITCODE }
