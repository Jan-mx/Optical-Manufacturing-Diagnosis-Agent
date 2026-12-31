#requires -Version 7.4
# Exercises Initialize-SimEnvironment against a throwaway .env without touching the real one.
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/common.ps1"
$real = $envFile
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("omda-env-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $tmp | Out-Null
$envFile = Join-Path $tmp '.env'
$root = $tmp
Copy-Item (Join-Path $PSScriptRoot '../.env.example') (Join-Path $tmp '.env.example')
$checks = 0
function Expect-Fail([string]$Name) {
    try { Initialize-SimEnvironment; throw "expected $Name to fail" }
    catch { if ($_.Exception.Message -eq "expected $Name to fail") { throw }; $script:checks++; Write-Host "  ok  $Name : $($_.Exception.Message)" }
}
try {
    Initialize-SimEnvironment
    $lines = [IO.File]::ReadAllLines($envFile) | Where-Object { $_ }
    if ($lines.Count -ne 24) { throw "expected 24 generated secrets, got $($lines.Count)" }
    $checks++; Write-Host '  ok  fresh .env has 24 secrets and no cloud fields'

    [IO.File]::AppendAllText($envFile, "`nKB_CLOUD=1`n")
    Expect-Fail 'cloud on without key/urls'

    [IO.File]::AppendAllText($envFile, "KB_API_KEY=sk-short`n")
    [IO.File]::AppendAllText($envFile, "KB_EMBED_URL=http://insecure`n")
    Expect-Fail 'non-https embed url'

    $all = [IO.File]::ReadAllText($envFile) -replace 'http://insecure','https://api.example.com/v1/embeddings'
    $all += "KB_RERANK_URL=https://api.example.com/v1/rerank`n"
    [IO.File]::WriteAllText($envFile, $all)
    Initialize-SimEnvironment
    $checks++; Write-Host '  ok  cloud on with valid https urls passes'

    $all = $all -replace 'KB_CLOUD=1','KB_CLOUD=0'
    [IO.File]::WriteAllText($envFile, $all)
    Initialize-SimEnvironment
    $checks++; Write-Host '  ok  cloud off ignores urls'

    $all = $all -replace 'KB_CLOUD=0','KB_CLOUD=1' -replace 'sk-short','sk-short'
    [IO.File]::WriteAllText($envFile, $all)
    Initialize-SimEnvironment
    $after = [IO.File]::ReadAllLines($envFile) | Where-Object { $_ }
    if ($after.Count -ne 28) { throw "optional fields must not be regenerated, got $($after.Count)" }
    $checks++; Write-Host '  ok  optional fields are preserved, not regenerated'
    foreach ($length in 0,11,12) {
        $testPassword = [guid]::NewGuid().ToString('N').Substring(0,$length)
        [IO.File]::WriteAllLines($envFile,[string[]]($lines -replace '^MGMT_ADMIN_PASSWORD=.*$',"MGMT_ADMIN_PASSWORD=$testPassword"))
        if ($length -lt 12) { Expect-Fail "admin length $length" }
        else { Initialize-SimEnvironment; $checks++ }
    }
    Write-Host "env validation: $checks checks passed"
}
finally {
    $envFile = $real
    Remove-Item -LiteralPath $tmp -Recurse -Force
}
