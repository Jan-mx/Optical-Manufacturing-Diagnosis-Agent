#requires -Version 7.4
. "$PSScriptRoot/common.ps1"
Test-SimContext
$endpoint = 'http://127.0.0.1:5180/api/v1'
$payload = [IO.File]::ReadAllText((Join-Path $root 'contracts/examples/valid/initial.json')) | ConvertFrom-Json -DateKind String
$payload.deviceId = 'SIM-03'
$payload.eventId = [Guid]::NewGuid().ToString()
$payload.workOrderId = 'WO-DEVICE-' + $payload.eventId.Substring(0,8)
$payload.productSN = 'SN-' + $payload.eventId.Substring(0,8)
$payload.testTime = [DateTime]::UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ")
foreach ($identity in 'STATION_ONE_TOKEN','STATION_THREE_TOKEN','STATION_THREE_TOKEN') {
    $headers = @{ Authorization = "Bearer $(Get-SimValue $identity)"; 'X-Attempt-Id' = [Guid]::NewGuid().ToString() }
    $response = Invoke-WebRequest "$endpoint/test-events" -Method Post -Headers $headers -NoProxy -SkipHttpErrorCheck -ContentType 'application/json' -Body ($payload | ConvertTo-Json -Depth 8)
    $expected = if ($identity -eq 'STATION_ONE_TOKEN') { 403 } else { 202 }
    if ($response.StatusCode -ne $expected) { throw "Device binding returned $($response.StatusCode) instead of $expected" }
}
$headers = @{ Authorization = "Bearer $(Get-SimValue 'TIMELINE_TOKEN')" }
foreach ($i in 1..60) {
    $row = Invoke-RestMethod "$endpoint/events/$($payload.eventId)/timeline" -NoProxy -Headers $headers
    if ($row.mes.status -eq 'effective' -and $row.qms.channelCount -eq 8 -and $row.mes.serverVersion -eq 1) {
        Write-Host "SIM-03 identity, retry, MES and QMS verified for $($payload.workOrderId)"
        return
    }
    Start-Sleep -Milliseconds 500
}
throw 'SIM-03 did not reach both consumers'
