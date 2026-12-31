#requires -Version 7.4
$ErrorActionPreference = 'Stop'
$api = 'http://127.0.0.1:5182/api/v1'
$session = [Microsoft.PowerShell.Commands.WebRequestSession]::new()
$scopes = Invoke-RestMethod "$api/scopes" -WebSession $session -NoProxy
$headers = @{ 'X-OMDA-Client' = 'workbench' }
function Invoke-WorkOrderCheck([string]$Source, [string]$Order) {
    $inputJson = @{ source=$Source; workOrderId=$Order; question='核对工单与 MES 数量差异' } | ConvertTo-Json
    $task = Invoke-RestMethod "$api/diagnoses" -Method Post -Body $inputJson -ContentType 'application/json; charset=utf-8' -Headers $headers -WebSession $session -NoProxy
    $path = "$api/diagnoses/$($task.id)"
    $stream = Invoke-WebRequest "$path/stream" -WebSession $session -NoProxy -TimeoutSec 105
    if ($stream.Content -notmatch '"completed"') { throw 'No completion event' }
    $record = Invoke-RestMethod "$path/report" -WebSession $session -NoProxy
    if ($record.status -ne 'completed' -or $record.workOrderId -ne $Order) { throw 'Wrong report' }
    $foreign = Invoke-WebRequest "$path/report" -SkipHttpErrorCheck -NoProxy
    if ($foreign.StatusCode -ne 401) { throw 'Anonymous access allowed' }
    $report = $record.report
    $first = $report.records[0]
    $detail = Invoke-RestMethod "$path/evidence/$($first.eventId)" -WebSession $session -NoProxy
    if ($detail.test.readings.Count -ne 8 -or $detail.test.productSN -ne $first.productSN) { throw 'Invalid reference' }
    if ($Source -eq 'live') {
        if (!$detail.received -or !$detail.mesAvailable -or $null -eq $detail.quality -or $detail.queueFresh) { throw 'Live source mismatch' }
    } else {
        $t = $report.totals
        if ($t.tests -ne $t.keys + $t.retests -or $t.matched -ne $t.mesEffective) { throw 'Inconsistent totals' }
        if ($report.findings | Where-Object { $_.kind -eq 'unknown' -and $_.level -ne 'L4' }) { throw 'Incorrect evidence grade' }
        if ($Source -eq 'stale' -and ($report.findings.kind -contains 'pending')) { throw 'Stale queue trusted' }
        if ($Source -eq 'demo' -and ($report.findings.kind -notcontains 'pending' -or $report.findings.kind -notcontains 'timeout_committed')) { throw 'Missing counterexample' }
    }
    Write-Host "Verified $Source report, SSE, access boundary and evidence"
}
Invoke-WorkOrderCheck demo $scopes.demoOrder
Invoke-WorkOrderCheck stale $scopes.demoOrder
if (!$scopes.orders.Count) { throw 'Run test-flow.ps1 first to populate live data.' }
Invoke-WorkOrderCheck live $scopes.orders[0]
