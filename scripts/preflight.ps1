#requires -Version 7.2
param([switch]$BuildTools)
. "$PSScriptRoot/common.ps1"

Test-SimContext
docker compose version
Initialize-SimEnvironment
Invoke-SimCompose config --quiet
if ($BuildTools) {
    Push-Location -LiteralPath $root
    try {
        if ((dotnet --version) -notmatch '^10\.') { throw 'Install .NET SDK 10.' }
        $nodeVersion = [version](node --version).TrimStart('v')
        if ($nodeVersion -lt [version]'22.12.0') { throw 'Use Node 22.12+.' }
        npm --version
        uv --version
        uv python find 3.11
    } finally { Pop-Location }
}
Write-Host 'Local simulation preflight passed.'
