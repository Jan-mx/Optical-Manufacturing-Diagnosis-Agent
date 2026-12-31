#requires -Version 7.4
. "$PSScriptRoot/common.ps1"
Test-SimContext
$directory = Join-Path $root 'infra/langfuse'
$file = Join-Path $directory '.env'
if (!(Test-Path -LiteralPath $file)) {
    $lines = foreach ($key in 'DB_PASSWORD','NEXTAUTH_SECRET','SALT','ENCRYPTION_KEY','INIT_USER_PASSWORD','PUBLIC_KEY','SECRET_KEY') {
        $prefix = switch ($key) { 'PUBLIC_KEY' {'pk-lf-'} 'SECRET_KEY' {'sk-lf-'} default {''} }
        $value = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
        "LANGFUSE_$key=$prefix$value"
    }
    $stream = [IO.File]::Open($file, 'CreateNew', 'Write', 'None')
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes(($lines + 'LANGFUSE_INIT_USER_EMAIL=local@omda.example') -join "`n")
        $stream.Write($bytes)
    } finally { $stream.Dispose() }
}
docker compose --project-directory $directory --env-file $file -f (Join-Path $directory 'compose.yaml') up -d --wait --wait-timeout 180
Write-Host 'Langfuse available on http://127.0.0.1:3000/ — use ./scripts/eval.ps1 -Trace'
