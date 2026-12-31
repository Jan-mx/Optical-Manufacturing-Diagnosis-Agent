#requires -Version 7.4

<#
.SYNOPSIS
    Repeatable end-to-end flow test for the V0.2 simulated production flow.

.DESCRIPTION
    Targets the local simulation only (default http://localhost:5180) and uses
    synthetic data exclusively. Devices are restricted to factory SIM, line L2
    and station S3 with device identities SIM-01 and SIM-02.

    Token resolution is delegated to the caller-provided function Get-SimValue:
      STATION_ONE_TOKEN  -> SIM-01
      STATION_TWO_TOKEN  -> SIM-02
      TIMELINE_TOKEN     -> GET /api/v1/events/{id}/timeline

    Coverage:
      - first FAIL test accepted with 202 {eventId, receivedAt}
      - same-ID same-content retry with a new X-Attempt-Id
      - same-ID different-content conflict (409)
      - invalid payloads (400): schema version, duplicate channel, short
        channel list, wrong channelCount
      - missing token (401) and wrong device or scope (403)
      - successor arriving before its predecessor (out-of-order)
      - two devices submitting successors on the same base version

    This script never touches Docker, containers, .env, or other project files.
#>

[CmdletBinding()]
param(
    [ValidateSet('http://127.0.0.1:5180','http://localhost:5180')]
    [string]$BaseUrl = 'http://127.0.0.1:5180',
    [int]$PollTimeoutSeconds = 60,
    [int]$PollIntervalMs = 1000
)

$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/common.ps1"

$script:BaseUrl = $BaseUrl.TrimEnd('/')
$script:Checks = 0
$script:Failures = [System.Collections.Generic.List[string]]::new()
$script:MesStatuses = @('pending', 'effective', 'history', 'disputed', 'review', 'missing', 'unavailable')
$script:QmsStatuses = @('recorded', 'missing', 'unavailable')

function Write-SimSection {
    param([Parameter(Mandatory)][string]$Title)
    Write-Host ''
    Write-Host "=== $Title ===" -ForegroundColor Cyan
}

function Get-SimToken {
    param([Parameter(Mandatory)][string]$Name)
    if ($null -eq (Get-Command Get-SimValue -ErrorAction SilentlyContinue)) {
        throw "Get-SimValue is not defined. Provide it so this test can resolve '$Name'."
    }
    $value = [string](Get-SimValue $Name)
    if ([string]::IsNullOrWhiteSpace($value)) {
        throw "Get-SimValue '$Name' returned an empty token."
    }
    return $value.Trim()
}

function Invoke-SimApi {
    param(
        [Parameter(Mandatory)][ValidateSet('GET', 'POST')][string]$Method,
        [Parameter(Mandatory)][string]$Path,
        [string]$Token,
        [string]$Body,
        [string]$AttemptId
    )
    $headers = @{}
    if ($Token) { $headers['Authorization'] = "Bearer $Token" }
    if ($AttemptId) { $headers['X-Attempt-Id'] = $AttemptId }
    $request = @{
        Method = $Method
        Uri = "$script:BaseUrl$Path"
        Headers = $headers
        TimeoutSec = 15
        SkipHttpErrorCheck = $true
        MaximumRedirection = 0
        NoProxy = $true
    }
    if ($Body) {
        $request['Body'] = $Body
        $request['ContentType'] = 'application/json'
    }
    return (Invoke-WebRequest @request)
}

function Send-SimEvent {
    param(
        [Parameter(Mandatory)][string]$BodyJson,
        [Parameter(Mandatory)][string]$Token
    )
    return (Invoke-SimApi -Method POST -Path '/api/v1/test-events' -Token $Token -Body $BodyJson -AttemptId ([guid]::NewGuid().ToString()))
}

function Submit-SimPayload {
    param(
        [Parameter(Mandatory)]$Payload,
        [Parameter(Mandatory)][string]$Token
    )
    return (Send-SimEvent -BodyJson ($Payload | ConvertTo-Json -Depth 8 -Compress) -Token $Token)
}

function Read-SimJson {
    param([Parameter(Mandatory)]$Response)
    if ([string]::IsNullOrWhiteSpace([string]$Response.Content)) { return $null }
    return ($Response.Content | ConvertFrom-Json)
}

function New-SimWorkOrder {
    $runId = [guid]::NewGuid().ToString('N').Substring(0, 8).ToUpperInvariant()
    return [pscustomobject]@{
        RunId = $runId
        WorkOrderId = "WO-$runId"
        ProductSN = "SN-$runId"
        EpochOne = "boot-$runId-a"
        EpochTwo = "boot-$runId-b"
    }
}

function New-SimEvent {
    param(
        [Parameter(Mandatory)][string]$DeviceId,
        [Parameter(Mandatory)][string]$WorkOrderId,
        [Parameter(Mandatory)][string]$ProductSN,
        [Parameter(Mandatory)][string]$Epoch,
        [Parameter(Mandatory)][int]$LocalSequence,
        [Parameter(Mandatory)][int]$AttemptNo,
        [Parameter(Mandatory)][int]$BaseVersion,
        [string]$PreviousEventId,
        [Parameter(Mandatory)][ValidateSet('PASS', 'FAIL', 'PENDING')][string]$TestResult,
        [bool]$IsOffline = $false
    )
    $channels = @(1..8 | ForEach-Object {
        [ordered]@{
            channel = $_
            metric = 'insertionLoss'
            sampleNo = 1
            value = if ($_ -eq 4 -and $TestResult -eq 'FAIL') { '1.250' } else { "0.$(800 + $_)" }
            unit = 'dB'
        }
    })
    return [ordered]@{
        schemaVersion = 1
        eventType = 'test.completed'
        eventId = [guid]::NewGuid().ToString()
        deviceId = $DeviceId
        epoch = $Epoch
        localSequence = $LocalSequence
        factoryId = 'SIM'
        lineId = 'L2'
        stationId = 'S3'
        workOrderId = $WorkOrderId
        processCode = 'OP20'
        routeVisit = 1
        productSN = $ProductSN
        attemptNo = $AttemptNo
        previousEventId = if ($PreviousEventId) { $PreviousEventId } else { $null }
        baseVersion = $BaseVersion
        testTime = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ', [System.Globalization.CultureInfo]::InvariantCulture)
        isOffline = $IsOffline
        ruleVersion = 'R1'
        testSpecVersion = 'SPEC1'
        testResult = $TestResult
        channelCount = 8
        measurementRef = "sim/$WorkOrderId/$AttemptNo/$([guid]::NewGuid().ToString('N').Substring(0, 8))"
        channels = $channels
    }
}

function Copy-SimPayload {
    param([Parameter(Mandatory)]$Payload)
    return ($Payload | ConvertTo-Json -Depth 8 -Compress | ConvertFrom-Json)
}

function Get-SimTimeline {
    param(
        [Parameter(Mandatory)][string]$EventId,
        [switch]$AllowMissing
    )
    $response = Invoke-SimApi -Method GET -Path "/api/v1/events/$EventId/timeline" -Token (Get-SimToken 'TIMELINE_TOKEN')
    if ([int]$response.StatusCode -ne 200) {
        if ($AllowMissing) { return $null }
        throw "Timeline for $EventId returned HTTP $($response.StatusCode)."
    }
    return (Read-SimJson $response)
}

function Wait-SimTimeline {
    param(
        [Parameter(Mandatory)][string]$EventId,
        [Parameter(Mandatory)][scriptblock]$Condition,
        [Parameter(Mandatory)][string]$Description
    )
    $deadline = [DateTime]::UtcNow.AddSeconds($PollTimeoutSeconds)
    $lastState = 'no timeline response yet'
    while ($true) {
        $timeline = Get-SimTimeline -EventId $EventId -AllowMissing
        if ($null -ne $timeline) {
            $lastState = "mes=$($timeline.mes.status), qms=$($timeline.qms.status)"
            if (($timeline.qms.status -eq 'recorded') -and
                (@($timeline.deliveries | Where-Object publishedAt).Count -eq 2) -and
                (& $Condition $timeline)) { return $timeline }
        }
        if ([DateTime]::UtcNow -ge $deadline) {
            throw "Timed out after $PollTimeoutSeconds seconds waiting for timeline of $EventId ($Description). Last state: $lastState."
        }
        Start-Sleep -Milliseconds $PollIntervalMs
    }
}

function Assert-SimTrue {
    param(
        [AllowNull()][Parameter(Mandatory)]$Condition,
        [Parameter(Mandatory)][string]$Message
    )
    $script:Checks++
    if ($Condition) {
        Write-Host "  PASS $Message" -ForegroundColor Green
        return
    }
    $script:Failures.Add($Message)
    Write-Host "  FAIL $Message" -ForegroundColor Red
}

function Assert-SimEqual {
    param(
        [AllowNull()][Parameter(Mandatory)]$Expected,
        [AllowNull()][Parameter(Mandatory)]$Actual,
        [Parameter(Mandatory)][string]$Message
    )
    Assert-SimTrue ([string]$Expected -ceq [string]$Actual) "$Message (expected: $Expected, actual: $Actual)"
}

function Assert-SimStatus {
    param(
        [Parameter(Mandatory)]$Response,
        [Parameter(Mandatory)][int]$Expected,
        [Parameter(Mandatory)][string]$Message
    )
    $actual = if ($null -ne $Response) { [int]$Response.StatusCode } else { 0 }
    Assert-SimEqual $Expected $actual $Message
}

function Test-SimTimelineShape {
    param(
        [Parameter(Mandatory)]$Timeline,
        [Parameter(Mandatory)][string]$EventId
    )
    Assert-SimEqual $EventId ([string]$Timeline.eventId) "timeline eventId matches for $EventId"
    Assert-SimTrue (-not [string]::IsNullOrWhiteSpace([string]$Timeline.receivedAt)) "timeline receivedAt present for $EventId"
    Assert-SimTrue (($Timeline.attempts -is [int] -or $Timeline.attempts -is [long]) -and $Timeline.attempts -ge 1) "timeline attempts is a positive integer for $EventId"
    $deliveries = @($Timeline.deliveries)
    Assert-SimTrue ($deliveries.Count -ge 1) "timeline deliveries is non-empty for $EventId"
    foreach ($delivery in $deliveries) {
        Assert-SimTrue (-not [string]::IsNullOrWhiteSpace([string]$delivery.destination)) "timeline delivery destination present for $EventId"
        Assert-SimTrue (-not [string]::IsNullOrWhiteSpace([string]$delivery.publishedAt)) "timeline delivery publishedAt present for $EventId"
    }
    Assert-SimTrue ($null -ne $Timeline.mes) "timeline mes section present for $EventId"
    Assert-SimTrue ($Timeline.mes.status -in $script:MesStatuses) "timeline mes.status is valid for $EventId (actual: $($Timeline.mes.status))"
    Assert-SimTrue ($null -ne $Timeline.qms) "timeline qms section present for $EventId"
    Assert-SimTrue ($Timeline.qms.status -in $script:QmsStatuses) "timeline qms.status is valid for $EventId (actual: $($Timeline.qms.status))"
    if ([string]$Timeline.qms.status -ceq 'recorded') {
        Assert-SimEqual 8 $Timeline.qms.channelCount "timeline qms.channelCount is 8 for $EventId"
    }
}

function Invoke-SimScenarioFirstAndRetest {
    Write-SimSection 'Scenario 1: first FAIL, retry, conflict, invalid payloads, auth, retest PASS'
    $token = Get-SimToken 'STATION_ONE_TOKEN'
    $wo = New-SimWorkOrder
    Write-Host "  work order: $($wo.WorkOrderId), sn: $($wo.ProductSN)"

    $initial = New-SimEvent -DeviceId 'SIM-01' -WorkOrderId $wo.WorkOrderId -ProductSN $wo.ProductSN -Epoch $wo.EpochOne -LocalSequence 1 -AttemptNo 1 -BaseVersion 0 -TestResult 'FAIL'
    $initialBody = $initial | ConvertTo-Json -Depth 8 -Compress

    $firstResponse = Send-SimEvent -BodyJson $initialBody -Token $token
    Assert-SimStatus $firstResponse 202 'first FAIL event accepted with 202'
    $firstReceipt = Read-SimJson $firstResponse
    Assert-SimEqual $initial.eventId ([string]$firstReceipt.eventId) 'first receipt returns the same eventId'
    Assert-SimTrue (-not [string]::IsNullOrWhiteSpace([string]$firstReceipt.receivedAt)) 'first receipt returns receivedAt'

    $retryResponse = Send-SimEvent -BodyJson $initialBody -Token $token
    Assert-SimStatus $retryResponse 202 'same-ID same-content retry accepted with 202'
    $retryReceipt = Read-SimJson $retryResponse
    Assert-SimEqual $initial.eventId ([string]$retryReceipt.eventId) 'retry receipt keeps the same eventId'
    Assert-SimEqual ([string]$firstReceipt.receivedAt) ([string]$retryReceipt.receivedAt) 'retry returns the original receipt receivedAt'

    $conflict = Copy-SimPayload $initial
    $conflict.testResult = 'PASS'
    Assert-SimStatus (Submit-SimPayload $conflict -Token $token) 409 'same-ID different-content rejected with 409'

    # invalid payloads run on a throwaway work order so schema bugs cannot pollute the valid flow
    $invalid = New-SimWorkOrder
    $invalidEvent = New-SimEvent -DeviceId 'SIM-01' -WorkOrderId $invalid.WorkOrderId -ProductSN $invalid.ProductSN -Epoch $invalid.EpochOne -LocalSequence 1 -AttemptNo 1 -BaseVersion 0 -TestResult 'FAIL'

    $badSchemaVersion = Copy-SimPayload $invalidEvent
    $badSchemaVersion.schemaVersion = 2
    Assert-SimStatus (Submit-SimPayload $badSchemaVersion -Token $token) 400 'illegal schemaVersion rejected with 400'

    $duplicateChannel = Copy-SimPayload $invalidEvent
    $duplicateChannel.channels[7].channel = 7
    Assert-SimStatus (Submit-SimPayload $duplicateChannel -Token $token) 400 '8 readings with only 7 unique channels rejected with 400'

    $shortChannelList = Copy-SimPayload $invalidEvent
    $shortChannelList.channels = @($shortChannelList.channels | Select-Object -First 7)
    Assert-SimStatus (Submit-SimPayload $shortChannelList -Token $token) 400 '7 readings rejected with 400'

    $wrongChannelCount = Copy-SimPayload $invalidEvent
    $wrongChannelCount.channelCount = 7
    Assert-SimStatus (Submit-SimPayload $wrongChannelCount -Token $token) 400 'channelCount 7 rejected with 400'

    $missingToken = Invoke-SimApi -Method POST -Path '/api/v1/test-events' -Body $initialBody -AttemptId ([guid]::NewGuid().ToString())
    Assert-SimStatus $missingToken 401 'missing bearer token rejected with 401'

    $wrongDevice = New-SimEvent -DeviceId 'SIM-02' -WorkOrderId $invalid.WorkOrderId -ProductSN $invalid.ProductSN -Epoch $invalid.EpochTwo -LocalSequence 1 -AttemptNo 1 -BaseVersion 0 -TestResult 'FAIL'
    Assert-SimStatus (Submit-SimPayload $wrongDevice -Token $token) 403 'SIM-02 payload with SIM-01 token rejected with 403'

    $outsideScope = Copy-SimPayload $invalidEvent
    $outsideScope.factoryId = 'FACTORY-X'
    Assert-SimStatus (Submit-SimPayload $outsideScope -Token $token) 403 'payload outside SIM/L2/S3 rejected with 403'

    $timelineWithoutToken = Invoke-SimApi -Method GET -Path "/api/v1/events/$($initial.eventId)/timeline"
    Assert-SimStatus $timelineWithoutToken 401 'timeline without token rejected with 401'
    $stationRead = Invoke-SimApi -Method GET -Path "/api/v1/events/$($initial.eventId)/timeline" -Token $token
    Assert-SimStatus $stationRead 401 'station cannot use the timeline credential scope'
    Assert-SimStatus (Send-SimEvent -BodyJson $initialBody -Token (Get-SimToken TIMELINE_TOKEN)) 401 'timeline user cannot submit'

    $initialTimeline = Wait-SimTimeline -EventId $initial.eventId -Description 'initial FAIL applied by MES' -Condition { param($t) ($t.mes.status -in 'effective', 'history') -and ($null -ne $t.mes.serverVersion) }
    Test-SimTimelineShape $initialTimeline -EventId $initial.eventId
    Assert-SimEqual 'recorded' ([string]$initialTimeline.qms.status) 'initial FAIL recorded by QMS'
    Assert-SimEqual 3 $initialTimeline.attempts 'accept, retry and conflict are audited'
    Assert-SimEqual 2 $initialTimeline.deliveries.Count 'replay does not enqueue again'
    Assert-SimEqual 1 @($initialTimeline.uploads | Where-Object outcome -eq 'conflict').Count 'conflict recorded'
    $initialVersion = [long]$initialTimeline.mes.serverVersion

    $retest = New-SimEvent -DeviceId 'SIM-01' -WorkOrderId $wo.WorkOrderId -ProductSN $wo.ProductSN -Epoch $wo.EpochOne -LocalSequence 2 -AttemptNo 2 -BaseVersion $initialVersion -PreviousEventId $initial.eventId -TestResult 'PASS'
    Assert-SimStatus (Submit-SimPayload $retest -Token $token) 202 'retest PASS accepted with 202'

    $retestTimeline = Wait-SimTimeline -EventId $retest.eventId -Description 'retest PASS applied by MES' -Condition { param($t) ($t.mes.status -in 'effective', 'history') -and ($null -ne $t.mes.serverVersion) }
    Test-SimTimelineShape $retestTimeline -EventId $retest.eventId
    Assert-SimEqual 'recorded' ([string]$retestTimeline.qms.status) 'retest PASS recorded by QMS'
    Assert-SimEqual ($initialVersion + 1) ([long]$retestTimeline.mes.serverVersion) 'retest MES version is baseVersion plus 1'

    $initialAfterRetest = Wait-SimTimeline -EventId $initial.eventId -Description 'initial FAIL kept as history' -Condition { param($t) $t.mes.status -ceq 'history' }
    Assert-SimEqual $initialVersion ([long]$initialAfterRetest.mes.serverVersion) 'initial FAIL keeps its version in history'
}

function Invoke-SimScenarioOutOfOrder {
    Write-SimSection 'Scenario 2: successor arrives before its predecessor'
    $token = Get-SimToken 'STATION_ONE_TOKEN'
    $wo = New-SimWorkOrder
    Write-Host "  work order: $($wo.WorkOrderId), sn: $($wo.ProductSN)"

    $orphan = New-SimEvent -DeviceId 'SIM-01' -WorkOrderId $wo.WorkOrderId -ProductSN $wo.ProductSN -Epoch $wo.EpochOne -LocalSequence 2 -AttemptNo 2 -BaseVersion 1 -PreviousEventId ([guid]::NewGuid().ToString()) -TestResult 'PASS' -IsOffline $true
    Assert-SimStatus (Submit-SimPayload $orphan -Token $token) 202 'orphan successor accepted with 202'

    $null = Wait-SimTimeline -EventId $orphan.eventId -Description 'orphan successor held without finalizing' -Condition { param($t) $t.mes.status -eq 'pending' }

    $parent = New-SimEvent -DeviceId 'SIM-01' -WorkOrderId $wo.WorkOrderId -ProductSN $wo.ProductSN -Epoch $wo.EpochOne -LocalSequence 1 -AttemptNo 1 -BaseVersion 0 -TestResult 'FAIL'
    $parent.eventId = $orphan.previousEventId
    Assert-SimStatus (Submit-SimPayload $parent -Token $token) 202 'late predecessor accepted with 202'

    $parentTimeline = Wait-SimTimeline -EventId $parent.eventId -Description 'late predecessor applied by MES' -Condition { param($t) ($t.mes.status -in 'effective', 'history') -and ($null -ne $t.mes.serverVersion) }
    Test-SimTimelineShape $parentTimeline -EventId $parent.eventId
    Assert-SimEqual 1 ([long]$parentTimeline.mes.serverVersion) 'late predecessor became version 1'

    $resolved = Wait-SimTimeline -EventId $orphan.eventId -Description 'orphan successor resolved after predecessor arrives' -Condition { param($t) ($t.mes.status -in 'effective', 'history') -and ($null -ne $t.mes.serverVersion) -and ([string]$t.qms.status -ceq 'recorded') }
    Test-SimTimelineShape $resolved -EventId $orphan.eventId
    Assert-SimEqual 2 ([long]$resolved.mes.serverVersion) 'orphan successor resolved as version 2'
}

function Invoke-SimScenarioBranch {
    Write-SimSection 'Scenario 3: same-base successors from SIM-01 and SIM-02'
    $tokenOne = Get-SimToken 'STATION_ONE_TOKEN'
    $tokenTwo = Get-SimToken 'STATION_TWO_TOKEN'
    $wo = New-SimWorkOrder
    Write-Host "  work order: $($wo.WorkOrderId), sn: $($wo.ProductSN)"

    $initial = New-SimEvent -DeviceId 'SIM-01' -WorkOrderId $wo.WorkOrderId -ProductSN $wo.ProductSN -Epoch $wo.EpochOne -LocalSequence 1 -AttemptNo 1 -BaseVersion 0 -TestResult 'FAIL'
    Assert-SimStatus (Submit-SimPayload $initial -Token $tokenOne) 202 'initial FAIL accepted with 202'

    $initialTimeline = Wait-SimTimeline -EventId $initial.eventId -Description 'initial FAIL applied by MES' -Condition { param($t) ($t.mes.status -in 'effective', 'history') -and ($null -ne $t.mes.serverVersion) }
    Test-SimTimelineShape $initialTimeline -EventId $initial.eventId
    $baseVersion = [long]$initialTimeline.mes.serverVersion

    $branchOne = New-SimEvent -DeviceId 'SIM-01' -WorkOrderId $wo.WorkOrderId -ProductSN $wo.ProductSN -Epoch $wo.EpochOne -LocalSequence 2 -AttemptNo 2 -BaseVersion $baseVersion -PreviousEventId $initial.eventId -TestResult 'PASS'
    Assert-SimStatus (Submit-SimPayload $branchOne -Token $tokenOne) 202 'SIM-01 successor accepted with 202'

    $branchTwo = New-SimEvent -DeviceId 'SIM-02' -WorkOrderId $wo.WorkOrderId -ProductSN $wo.ProductSN -Epoch $wo.EpochTwo -LocalSequence 1 -AttemptNo 2 -BaseVersion $baseVersion -PreviousEventId $initial.eventId -TestResult 'PASS' -IsOffline $true
    Assert-SimStatus (Submit-SimPayload $branchTwo -Token $tokenTwo) 202 'SIM-02 successor accepted with 202'

    $branches = @(
        @{ Label = 'SIM-01 successor'; EventId = $branchOne.eventId },
        @{ Label = 'SIM-02 successor'; EventId = $branchTwo.eventId }
    )
    foreach ($branch in $branches) {
        $timeline = Wait-SimTimeline -EventId $branch.EventId -Description "$($branch.Label) retained as a disputed branch" -Condition { param($t) $t.mes.status -eq 'disputed' }
        Test-SimTimelineShape $timeline -EventId $branch.EventId
        Assert-SimEqual 'recorded' ([string]$timeline.qms.status) "$($branch.Label) recorded by QMS"
        Assert-SimTrue ($null -eq $timeline.mes.serverVersion) "$($branch.Label) has no auto-assigned MES version"
    }
}

function Test-ConcurrentIntake {
    Write-SimSection 'Scenario 4: eight simultaneous copies of a new event'
    $wo = New-SimWorkOrder
    $event = New-SimEvent -DeviceId 'SIM-01' -WorkOrderId $wo.WorkOrderId -ProductSN $wo.ProductSN -Epoch $wo.EpochOne -LocalSequence 1 -AttemptNo 1 -BaseVersion 0 -TestResult 'PASS'
    $body = $event | ConvertTo-Json -Depth 8 -Compress
    $token = Get-SimToken STATION_ONE_TOKEN
    $handler = [Net.Http.HttpClientHandler]::new()
    $handler.AllowAutoRedirect = $false
    $handler.UseProxy = $false
    $client = [Net.Http.HttpClient]::new($handler)
    try {
        $client.Timeout = [TimeSpan]::FromSeconds(15)
        $tasks = foreach ($n in 1..8) {
            $request = [Net.Http.HttpRequestMessage]::new([Net.Http.HttpMethod]::Post, "$script:BaseUrl/api/v1/test-events")
            $request.Headers.Add('Authorization',"Bearer $token")
            $request.Headers.Add('X-Attempt-Id',[guid]::NewGuid().ToString())
            $request.Content = [Net.Http.StringContent]::new($body,[Text.Encoding]::UTF8,'application/json')
            $client.SendAsync($request)
        }
        $receipts = foreach ($task in $tasks) {
            $response = $task.GetAwaiter().GetResult()
            Assert-SimEqual 202 ([int]$response.StatusCode) 'concurrent replay accepted'
            $response.Content.ReadAsStringAsync().GetAwaiter().GetResult()
            $response.Dispose()
        }
        Assert-SimEqual 1 @($receipts | Sort-Object -Unique).Count 'one immutable receipt'
    } finally { $client.Dispose() }
    $trace = Wait-SimTimeline -EventId $event.eventId -Description 'concurrent intake' -Condition { param($t) $t.mes.status -eq 'effective' }
    Assert-SimEqual 8 $trace.attempts 'eight attempts recorded'
    Assert-SimEqual 1 @($trace.uploads | Where-Object outcome -eq 'accepted').Count 'one initial acceptance'
    Assert-SimEqual 2 $trace.deliveries.Count 'one task per destination'
    Assert-SimEqual 1 $trace.mes.serverVersion 'no spurious MES version'
    $unapproved = New-SimEvent -DeviceId 'SIM-01' -WorkOrderId $wo.WorkOrderId -ProductSN $wo.ProductSN -Epoch $wo.EpochOne -LocalSequence 2 -AttemptNo 2 -BaseVersion 1 -PreviousEventId $event.eventId -TestResult 'FAIL'
    Assert-SimStatus (Submit-SimPayload $unapproved -Token $token) 202 'unauthorized retest retained as evidence'
    $review = Wait-SimTimeline -EventId $unapproved.eventId -Description 'post-PASS review' -Condition { param($t) $t.mes.status -eq 'review' }
    Assert-SimTrue ($null -eq $review.mes.serverVersion) 'no version for unapproved retest'
}

Write-SimSection "OMDA V0.2 simulated flow test ($script:BaseUrl)"
Test-ConcurrentIntake
try { Invoke-SimScenarioFirstAndRetest }
catch {
    $script:Failures.Add("Scenario 1 aborted: $($_.Exception.Message)")
    Write-Host "  FAIL Scenario 1 aborted: $($_.Exception.Message)" -ForegroundColor Red
}
try { Invoke-SimScenarioOutOfOrder }
catch {
    $script:Failures.Add("Scenario 2 aborted: $($_.Exception.Message)")
    Write-Host "  FAIL Scenario 2 aborted: $($_.Exception.Message)" -ForegroundColor Red
}
try { Invoke-SimScenarioBranch }
catch {
    $script:Failures.Add("Scenario 3 aborted: $($_.Exception.Message)")
    Write-Host "  FAIL Scenario 3 aborted: $($_.Exception.Message)" -ForegroundColor Red
}

Write-Host ''
if ($script:Failures.Count -gt 0) {
    Write-Host "test-flow finished: $($script:Checks) checks, $($script:Failures.Count) failed:" -ForegroundColor Red
    foreach ($failure in $script:Failures) { Write-Host " - $failure" -ForegroundColor Red }
    if ($MyInvocation.InvocationName -ne '.') { exit 1 }
}
else {
    Write-Host "test-flow finished: $($script:Checks) checks, all passed." -ForegroundColor Green
}
