#requires -Version 7.4
param(
    [ValidateRange(10000, 100000)][int]$Count = 10000
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$root = Split-Path -Parent $PSScriptRoot
$project = Join-Path $root 'tests/Station.Scale/Station.Scale.csproj'

dotnet run --project $project -c Release -p:RestoreLockedMode=true -- --count $Count
if ($LASTEXITCODE) { exit $LASTEXITCODE }
