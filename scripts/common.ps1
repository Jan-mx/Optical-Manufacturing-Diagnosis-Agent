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

function Initialize-SimEnvironment {
    $keys = 'POSTGRES_PASSWORD','OMDA_APP_PASSWORD','REDIS_PASSWORD','RABBITMQ_PASSWORD'
    if (!(Test-Path -LiteralPath $envFile)) {
        $values = foreach ($key in $keys) {
            $key + '=' + [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24))
        }
        New-Item -Path $envFile -ItemType File -Value ($values -join [Environment]::NewLine) | Out-Null
        Write-Host 'Created .env for the local simulation. Keep it with the persistent volumes.'
    }
    $config = @{}
    foreach ($line in [IO.File]::ReadAllLines($envFile)) {
        if ($line -match '^\s*(#|$)') { continue }
        if ($line -cnotmatch '^([A-Z_]+)=([a-zA-Z0-9]{32,64})$' -or $Matches[1] -notin $keys -or $config.ContainsKey($Matches[1])) {
            throw 'Invalid .env format. See .env.example.'
        }
        $config[$Matches[1]] = $Matches[2]
    }
    if (($config.Values | Sort-Object -Unique).Count -ne $keys.Count) { throw 'Set four unique credentials in .env.' }
    foreach ($key in $keys) {
        if (Test-Path -LiteralPath "Env:$key") { throw "Unset $key to avoid overriding local credentials." }
    }
}
