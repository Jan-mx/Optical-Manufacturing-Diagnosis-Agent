#requires -Version 7.4

<#
.SYNOPSIS
    Verifies read-only work order and product trace endpoints.

.DESCRIPTION
    Uses the local simulation at http://127.0.0.1:5180 and the TIMELINE_TOKEN
    from the local .env file. Credentials are never emitted to output.
#>

[CmdletBinding()]
param(
    [ValidateSet('http://127.0.0.1:5180','http://localhost:5180')]
    [string]$BaseUrl = 'http://127.0.0.1:5180',
    [switch]$SkipFlowTest
)

$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/common.ps1"

$script:BaseUrl = $BaseUrl.TrimEnd('/')
$script:Checks = 0
$script:Failures = [System.Collections.Generic.List[string]]::new()

function Write-TraceSection {
    param([Parameter(Mandatory)][string]$Title)
    Write-Host ''
    Write-Host "=== $Title ===" -ForegroundColor Cyan
}

function Get-TraceToken {
    $value = [string](Get-SimValue 'TIMELINE_TOKEN')
    if ([string]::IsNullOrWhiteSpace($value)) { throw 'TIMELINE_TOKEN is empty.' }
    return $value.Trim()
}

function Invoke-TraceApi {
    param(
        [Parameter(Mandatory)][ValidateSet('GET','POST')][string]$Method,
        [Parameter(Mandatory)][string]$Path,
        [string]$Token,
        [string]$Body
    )
    $headers = @{}
    if ($Token) { $headers['Authorization'] = "Bearer $Token" }
    $request = @{
        Method = $Method
        Uri = "$script:BaseUrl$Path"
        Headers = $headers
        TimeoutSec = 30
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

function Read-TraceJson {
    param([Parameter(Mandatory)]$Response)
    if ([string]::IsNullOrWhiteSpace([string]$Response.Content)) { return $null }
    return ($Response.Content | ConvertFrom-Json)
}

function Assert-TraceTrue {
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

function Assert-TraceEqual {
    param(
        [AllowNull()][Parameter(Mandatory)]$Expected,
        [AllowNull()][Parameter(Mandatory)]$Actual,
        [Parameter(Mandatory)][string]$Message
    )
    Assert-TraceTrue ([string]$Expected -ceq [string]$Actual) "$Message (expected: $Expected, actual: $Actual)"
}

function Assert-TraceStatus {
    param(
        [Parameter(Mandatory)]$Response,
        [Parameter(Mandatory)][int]$Expected,
        [Parameter(Mandatory)][string]$Message
    )
    Assert-TraceEqual $Expected ([int]$Response.StatusCode) $Message
}

if (!$SkipFlowTest) {
    Write-TraceSection 'Seed simulation flow'
    & (Join-Path $PSScriptRoot 'test-flow.ps1') -BaseUrl $BaseUrl
    if ($LASTEXITCODE) { throw 'test-flow.ps1 failed; trace validation stopped.' }
}

Write-TraceSection "Trace endpoint validation ($script:BaseUrl)"
$token = Get-TraceToken
$ordersResponse = Invoke-TraceApi -Method GET -Path '/api/v1/trace/orders?limit=50&offset=0' -Token $token
Assert-TraceStatus $ordersResponse 200 'trace orders returns 200'
$orders = @(Read-TraceJson $ordersResponse)
Assert-TraceTrue ($orders.Count -ge 1) 'trace orders contains at least one work order'
$firstOrder = $orders[0]
Assert-TraceTrue (![string]::IsNullOrWhiteSpace([string]$firstOrder.workOrderId)) 'trace order has workOrderId'

$orderResponse = Invoke-TraceApi -Method GET -Path "/api/v1/trace/orders/$($firstOrder.workOrderId)" -Token $token
Assert-TraceStatus $orderResponse 200 'trace order detail returns 200'
$orderDetail = Read-TraceJson $orderResponse
$products = @($orderDetail.products)
Assert-TraceEqual ([string]$firstOrder.productCount) ([string]$products.Count) 'product count matches detail products'
Assert-TraceTrue ($products.Count -ge 1) 'trace order detail contains a product'
foreach ($product in $products) {
    Assert-TraceTrue (![string]::IsNullOrWhiteSpace([string]$product.latestEventId)) "product has latestEventId ($($product.productSN))"
}

$firstProduct = $products | Select-Object -First 1
$sn = [string]$firstProduct.productSN
$productResponse = Invoke-TraceApi -Method GET -Path "/api/v1/trace/products/$sn`?order=$($firstOrder.workOrderId)" -Token $token
Assert-TraceStatus $productResponse 200 'trace product history returns 200'
$productDetail = Read-TraceJson $productResponse
$history = @($productDetail.history)
Assert-TraceTrue ($history.Count -ge 1) 'trace product history is non-empty'
foreach ($item in $history) {
    $readings = @($item.readings)
    Assert-TraceEqual 8 ([string]$readings.Count) "history event has 8 readings ($($item.eventId))"
}

$anonymous = Invoke-TraceApi -Method GET -Path '/api/v1/trace/orders'
Assert-TraceStatus $anonymous 401 'anonymous trace request rejected with 401'
$badOrder = Invoke-TraceApi -Method GET -Path '/api/v1/trace/orders/bad~order' -Token $token
Assert-TraceStatus $badOrder 400 'invalid work order rejected with 400'

Write-Host ''
if ($script:Failures.Count -gt 0) {
    Write-Host "test-trace finished: $($script:Checks) checks, $($script:Failures.Count) failed:" -ForegroundColor Red
    foreach ($failure in $script:Failures) { Write-Host " - $failure" -ForegroundColor Red }
    exit 1
}
else {
    Write-Host "test-trace finished: $($script:Checks) checks, all passed." -ForegroundColor Green
}
