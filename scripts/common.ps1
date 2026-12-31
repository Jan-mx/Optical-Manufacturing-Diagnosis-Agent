#requires -Version 7.4
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root '.env'

function Invoke-SimCompose {
    docker compose --project-name omda-sim --project-directory $root --env-file $envFile -f (Join-Path $root 'compose.yaml') @args
    if ($LASTEXITCODE) { throw "Compose failed ($LASTEXITCODE)" }
}

function Test-SimContext {
    if ($env:DOCKER_HOST -or (docker context inspect --format '{{.Endpoints.docker.Host}}') -notmatch '^(npipe|unix)://') {
        throw 'Select a local Docker context and unset DOCKER_HOST.'
    }
    if ((docker info --format '{{.OSType}}') -ne 'linux') { throw 'Start a local Linux container engine.' }
}

function Get-SimValue([string]$Name) {
    foreach ($line in [IO.File]::ReadAllLines($envFile)) {
        if ($line.StartsWith("$Name=")) { return $line.Substring($Name.Length + 1) }
    }
    throw "Missing simulation credential $Name"
}

function Initialize-SimEnvironment {
    $keys = foreach ($row in [IO.File]::ReadAllLines((Join-Path $root '.env.example'))) {
        if ($row -cmatch '^([A-Z_]+)=') { $Matches[1] }
    }
    # Optional cloud settings are free-form and never auto-generated.
    $optional = @('KB_CLOUD','KB_API_KEY','KB_EMBED_URL','KB_RERANK_URL','KB_EMBED_MODEL','KB_RERANK_MODEL')
    $existing = Test-Path -LiteralPath $envFile
    $config = @{}
    $lines = if ($existing) { [IO.File]::ReadAllLines($envFile) }
    foreach ($line in $lines) {
        if ($line -match '^\s*(#|$)') { continue }
        if ($line -cnotmatch '^([A-Z_]+)=(.*)$' -or $Matches[1] -notin $keys -or $config.ContainsKey($Matches[1])) {
            throw 'Invalid .env format. See .env.example.'
        }
        $config[$Matches[1]] = $Matches[2]
    }
    $secrets = $config.GetEnumerator() | Where-Object { $_.Key -notin $optional }
    if (@($secrets.Value | Sort-Object -Unique).Count -ne @($secrets).Count) { throw 'Use unique credentials in .env.' }
    foreach ($entry in $secrets) {
        $pattern = if ($entry.Key -eq 'MGMT_ADMIN_PASSWORD') { '^[a-zA-Z0-9_.!@-]{12,128}$' } else { '^[a-zA-Z0-9]{32,64}$' }
        if ($entry.Value -cnotmatch $pattern) { throw "Invalid credential $($entry.Key)." }
    }
    if ($config['KB_CLOUD'] -eq '1') {
        foreach ($key in 'KB_API_KEY','KB_EMBED_URL','KB_RERANK_URL') {
            if (!$config[$key]) { throw "KB_CLOUD=1 requires $key." }
        }
        foreach ($key in 'KB_EMBED_URL','KB_RERANK_URL') {
            if ($config[$key] -notmatch '^https://') { throw "$key must be an HTTPS URL." }
        }
    }
    # Only extend complete v0.1/v0.2 files. Never replace missing existing secrets.
    if ($existing -and @($secrets).Count -notin 4,14,15,18,19,20,24) {
        throw 'Incomplete credentials. Restore the .env matching this simulation.'
    }
    foreach ($key in $keys) {
        if (Test-Path -LiteralPath "Env:$key") { throw "Unset $key to avoid overriding local credentials." }
    }
    $add = foreach ($key in $keys) {
        if (!$config.ContainsKey($key) -and $key -notin $optional) {
            $key + '=' + [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24))
        }
    }
    if ($add) {
        [IO.File]::AppendAllLines($envFile, [string[]](@('') + $add))
        Write-Host 'Generated missing local simulation credentials. Keep .env with the volumes.'
    }
}
