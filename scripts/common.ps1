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
        if ($row -cmatch '^([A-Z_]+)=$') { $Matches[1] }
    }
    $existing = Test-Path -LiteralPath $envFile
    $config = @{}
    $lines = if ($existing) { [IO.File]::ReadAllLines($envFile) }
    foreach ($line in $lines) {
        if ($line -match '^\s*(#|$)') { continue }
        if ($line -cnotmatch '^([A-Z_]+)=([a-zA-Z0-9]{32,64})$' -or $Matches[1] -notin $keys -or $config.ContainsKey($Matches[1])) {
            throw 'Invalid .env format. See .env.example.'
        }
        $config[$Matches[1]] = $Matches[2]
    }
    if (@($config.Values | Sort-Object -Unique).Count -ne $config.Count) { throw 'Use unique credentials in .env.' }
    # Only extend complete v0.1/v0.2 files. Never replace missing existing secrets.
    if ($existing -and ($config.Count -notin 4,14,15,$keys.Count -or
            ($keys[0..($config.Count-1)] | Where-Object { !$config.ContainsKey($_) }))) {
        throw 'Incomplete credentials. Restore the .env matching this simulation.'
    }
    foreach ($key in $keys) {
        if (Test-Path -LiteralPath "Env:$key") { throw "Unset $key to avoid overriding local credentials." }
    }
    $add = foreach ($key in $keys) {
        if (!$config.ContainsKey($key)) {
            $key + '=' + [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24))
        }
    }
    if ($add) {
        [IO.File]::AppendAllLines($envFile, [string[]](@('') + $add))
        Write-Host 'Generated missing local simulation credentials. Keep .env with the volumes.'
    }
}
