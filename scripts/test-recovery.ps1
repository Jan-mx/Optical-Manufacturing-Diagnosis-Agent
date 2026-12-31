#requires -Version 7.4
# Intentionally pauses one simulation consumer at a time. Run on the isolated demo only.
. "$PSScriptRoot/common.ps1"
Test-SimContext
$api = 'http://127.0.0.1:5180/api/v1'
$timeline = @{ Authorization = 'Bearer ' + (Get-SimValue 'TIMELINE_TOKEN') }

function Wait-ConsumerEvidence([guid]$EventId, [string]$Paused) {
    $until = [datetime]::UtcNow.AddSeconds(45)
    do {
        $trace = Invoke-RestMethod "$api/events/$EventId/timeline" -Headers $timeline -NoProxy -TimeoutSec 8
        $mes = if ($Paused -eq 'mes') { 'unavailable' } else { 'effective' }
        $qms = if ($Paused -eq 'qms') { 'unavailable' } else { 'recorded' }
        if ($trace.mes.status -eq $mes -and $trace.qms.status -eq $qms -and
            @($trace.deliveries | Where-Object publishedAt).Count -eq 2) { return $trace }
        Start-Sleep -Milliseconds 500
    } while ([datetime]::UtcNow -lt $until)
    throw "Consumer recovery timed out for $EventId ($($trace.mes.status), $($trace.qms.status))"
}

foreach ($domain in 'mes','qms') {
    $id = [guid]::NewGuid().ToString()
    $payload = [IO.File]::ReadAllText((Join-Path $root 'contracts/examples/valid/initial.json')) | ConvertFrom-Json
    $payload.eventId = $id
    $payload.workOrderId = "RECOVERY-$id"
    $payload.epoch = "epoch-$id"
    $body = $payload | ConvertTo-Json -Depth 6 -Compress
    $headers = @{ Authorization = 'Bearer ' + (Get-SimValue 'STATION_ONE_TOKEN') }
    try {
        Invoke-SimCompose stop $domain
        foreach ($attempt in 1..2) {
            $headers['X-Attempt-Id'] = [guid]::NewGuid().ToString()
            $response = Invoke-WebRequest "$api/test-events" -Method Post -ContentType application/json -Body $body -Headers $headers -NoProxy
            if ($response.StatusCode -ne 202) { throw "Intake failed for $id" }
        }
        $trace = Wait-ConsumerEvidence $id $domain
        if ($trace.attempts -ne 2 -or $trace.deliveries.Count -ne 2) { throw 'Duplicate outbox or missing attempt.' }

        # Reproduce loss of publisher confirmation for this run only. The paused
        # consumer should receive two messages but apply a single transaction.
        $sql = "UPDATE intake.outbox SET published_at=NULL,next_at=now() WHERE event_id='$id' AND destination='$domain' RETURNING event_id"
        $changed = Invoke-SimCompose run --rm --no-deps migrate -d omda_intake -Atqc $sql
        if ($changed -ne $id) { throw 'Replay did not target exactly one task.' }
        $trace = Wait-ConsumerEvidence $id $domain
        if (@($trace.publications | Where-Object outcome -eq 'published').Count -lt 3) { throw 'Missing duplicate publish.' }
    } finally {
        Invoke-SimCompose up --no-build -d --wait --wait-timeout 90 $domain
    }
    $trace = Wait-ConsumerEvidence $id ''
    if ($trace.mes.serverVersion -ne 1 -or $trace.qms.channelCount -ne 8) { throw 'Duplicate business effect.' }
    Write-Host "Recovered $domain for $id with one MES version and eight QMS readings."
}
