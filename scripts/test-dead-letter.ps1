#requires -Version 7.4
# Opt-in broker test. Keep the two dead letters as evidence. Never expose a
# web endpoint for this admin-only fixture or use the regular station token.
. "$PSScriptRoot/common.ps1"
Test-SimContext

function Get-DeadLetterCounts {
    $counts = @{}
    $rows = Invoke-SimCompose exec -T rabbitmq rabbitmqctl -q list_queues -p omda --no-table-headers name messages
    foreach ($row in $rows) {
        if ($row -match '^omda\.(mes|qms)\.dead\s+(\d+)$') { $counts[$Matches[1]] = [int]$Matches[2] }
    }
    if ($counts.Count -ne 2) { throw 'Expected both simulation dead letter queues.' }
    return $counts
}

$before = Get-DeadLetterCounts
$id = [guid]::NewGuid().ToString()
# Deliberately insert an invalid synthetic message after the HTTP boundary.
$sql = @"
WITH fixture AS (
    INSERT INTO intake.events(event_id,payload)
    VALUES ('$id',jsonb_build_object('eventId','$id','fixture','invalid-for-dead-letter'))
    RETURNING event_id
)
INSERT INTO intake.outbox(event_id,destination)
SELECT event_id,destination FROM fixture CROSS JOIN (VALUES ('mes'),('qms')) d(destination)
"@
Invoke-SimCompose run --rm --no-deps migrate -d omda_intake -Atqc $sql
$until = [datetime]::UtcNow.AddSeconds(40)
do {
    Start-Sleep -Seconds 2
    $after = Get-DeadLetterCounts
    if ($after.mes -eq $before.mes + 1 -and $after.qms -eq $before.qms + 1) {
        foreach ($domain in 'mes','qms') {
            $count = Invoke-SimCompose run --rm --no-deps migrate -d "omda_$domain" -Atqc "SELECT count(*) FROM $domain.events WHERE event_id='$id'"
            if ($count -ne '0') { throw "Invalid event reached $domain storage." }
        }
        Write-Host "Verified dead letters on both queues for $id. No MES or QMS business record."
        return
    }
} while ([datetime]::UtcNow -lt $until)
throw "Expected one additional dead letter in each queue for $id."
