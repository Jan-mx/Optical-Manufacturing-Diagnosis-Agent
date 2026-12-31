#requires -Version 7.3
. "$PSScriptRoot/common.ps1"
& "$PSScriptRoot/preflight.ps1"

$healthy = @(Invoke-SimCompose ps --status running --format '{{.Service}} {{.Health}}')
foreach ($name in 'postgres','rabbitmq','redis','ingestion','diagnosis','web','publisher','mes','qms','management') {
    if ("$name healthy" -notin $healthy) { throw "$name is not healthy." }
}

$permissions = Invoke-SimCompose exec -T rabbitmq rabbitmqctl -q list_permissions -p omda --no-table-headers
$expected = @(
    ('omda_publisher','^$','^omda\.events$','^$' -join "`t")
    ('omda_mes','^$','^$','^omda\.mes$' -join "`t")
    ('omda_qms','^$','^$','^omda\.qms$' -join "`t")
)
if (Compare-Object $expected $permissions -CaseSensitive) {
    throw 'Unexpected RabbitMQ permissions.'
}
$anonymous = Invoke-SimCompose exec -T redis redis-cli ping
$foreign = Invoke-SimCompose exec -T redis sh -ec 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli --user omda_cache get unrelated'
$admin = Invoke-SimCompose exec -T redis sh -ec 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli --user omda_cache CONFIG GET port'
if ("$anonymous" -notlike 'NOAUTH*' -or "$foreign" -notlike 'NOPERM*' -or "$admin" -notlike 'NOPERM*') {
    throw 'Unexpected Redis access.'
}

function Invoke-ProbeQuery([string]$Sql) {
    Invoke-SimCompose run --rm --no-deps migrate -Atq -c $Sql
}

# Add one synthetic record to the migrated table. Compare payloads and original
# timestamps, so even a truncate-and-reseed implementation cannot pass.
$id = [Guid]::NewGuid().ToString()
$snapshot = @"
SELECT md5(jsonb_agg(to_jsonb(e) ORDER BY event_id)::text)
    || (SELECT applied_at::text FROM app.migration_history WHERE migration_id = 'v0.1.001')
FROM app.simulation_baseline_events e;
"@
$insert = @"
INSERT INTO app.simulation_baseline_events (event_id, payload)
SELECT '$id', jsonb_set(payload, '{eventId}', to_jsonb('$id'::text))
FROM app.simulation_baseline_events
WHERE event_id = '531079f2-70b7-4cea-99c3-d40979fd25b9'
RETURNING event_id;
"@
if ((Invoke-ProbeQuery $insert) -ne $id) { throw 'Could not create migration probe.' }
try {
    $before = Invoke-ProbeQuery $snapshot
    if (!$before) { throw 'Missing pre-migration snapshot.' }
    foreach ($pass in 1..2) {
        Invoke-SimCompose run --rm --no-deps migrate
        if ((Invoke-ProbeQuery $snapshot) -cne $before) { throw "Data changed during migration $pass." }
    }
} finally {
    Invoke-ProbeQuery "DELETE FROM app.simulation_baseline_events WHERE event_id = '$id'"
}
Write-Host 'Verified service health, access controls and two migration passes.'
