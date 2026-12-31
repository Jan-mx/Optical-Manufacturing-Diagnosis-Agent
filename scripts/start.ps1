#requires -Version 7.2
param([switch]$InfrastructureOnly)
. "$PSScriptRoot/common.ps1"
& "$PSScriptRoot/preflight.ps1"
Write-Host 'Starting infrastructure...'
Invoke-SimCompose up -d --wait --wait-timeout 150 postgres redis rabbitmq
Write-Host 'Configuring RabbitMQ...'
Invoke-SimCompose exec -T rabbitmq sh /etc/rabbitmq/setup.sh
Write-Host 'Running database migrations...'
Invoke-SimCompose run --rm --no-deps migrate
if (!$InfrastructureOnly) {
    Write-Host 'Building application images...'
    Invoke-SimCompose build publisher ingestion diagnosis web management
    Invoke-SimCompose run --rm --no-deps sim-init
    Write-Host 'Building knowledge index...'
    Invoke-SimCompose run --rm --no-deps kb-migrate
    Invoke-SimCompose run --rm --no-deps kb-index
    Invoke-SimCompose up -d --no-build --wait --wait-timeout 150 publisher mes qms ingestion diagnosis web management
    foreach ($port in 5180..5183) {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:$port/health" -TimeoutSec 10
        if ($response.StatusCode -ne 200) { throw "Health check failed on $port" }
    }
    Write-Host 'Web simulation available on http://127.0.0.1:5182/'
}
Invoke-SimCompose ps
