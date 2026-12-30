#requires -Version 7.2
param([switch]$InfrastructureOnly)
. "$PSScriptRoot/common.ps1"
& "$PSScriptRoot/preflight.ps1"
Invoke-SimCompose up -d --wait --wait-timeout 150 postgres redis rabbitmq
Invoke-SimCompose exec -T rabbitmq rabbitmqctl set_permissions -p omda omda_publisher '^$' '^omda\.events$' '^$'
Invoke-SimCompose exec -T rabbitmq sh -ec 'rabbitmqctl -q authenticate_user "$RABBITMQ_DEFAULT_USER" "$RABBITMQ_DEFAULT_PASS" >/dev/null'
Invoke-SimCompose run --rm --no-deps migrate
if (!$InfrastructureOnly) {
    Invoke-SimCompose up -d --build --wait --wait-timeout 150 ingestion diagnosis web
    foreach ($port in 5180..5182) {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:$port/health" -TimeoutSec 10
        if ($response.StatusCode -ne 200) { throw "Health check failed on $port" }
    }
    Write-Host 'Web simulation available on http://127.0.0.1:5182/'
}
Invoke-SimCompose ps
