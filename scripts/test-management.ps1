#requires -Version 7.4
. "$PSScriptRoot/common.ps1"
Test-SimContext
$base = 'http://127.0.0.1:5182/api/v1'
function Invoke-WorkbenchCheck($session, $path, $body, [int[]]$expected) {
    $options = @{ WebSession=$session; Uri="$base/$path"; NoProxy=$true; SkipHttpErrorCheck=$true; TimeoutSec=40 }
    if ($null -ne $body) {
        $options.Method='POST'
        $options.Headers=@{'X-OMDA-Client'='workbench'}
        $options.ContentType='application/json'
        $options.Body=ConvertTo-Json $body -Depth 8
    }
    $result = Invoke-WebRequest @options
    if ($result.StatusCode -notin $expected) { throw "$path returned $($result.StatusCode) expected $expected" }
    if ($result.Content) { return $result.Content | ConvertFrom-Json }
}
Import-Module Microsoft.PowerShell.Utility
$admin = [Microsoft.PowerShell.Commands.WebRequestSession]::new()
$station = [Microsoft.PowerShell.Commands.WebRequestSession]::new()
$null = Invoke-WorkbenchCheck $admin 'trace/orders' $null 401
$null = Invoke-WorkbenchCheck $admin 'management/users' $null 401
$null = Invoke-WorkbenchCheck $admin 'mgmt/login' @{username='admin';password=(Get-SimValue 'MGMT_ADMIN_PASSWORD')} 200
$me = Invoke-WorkbenchCheck $admin 'mgmt/session' $null 200
if ($me.role -ne 'admin') { throw 'Missing admin role' }
$login = @{ username=('station-'+[guid]::NewGuid().ToString('N').Substring(0,10)); password=[guid]::NewGuid().ToString('N') }
$created = Invoke-WorkbenchCheck $admin 'management/users' ($login + @{ role='station_dev'; factoryId='SIM'; lineId='L2'; deviceIds=@('SIM-03') }) @(200,201)
$id=$created.userId
if (!$id) { throw 'Missing user ID' }
try {
    $null = Invoke-WorkbenchCheck $station 'mgmt/login' $login 200
    $null = Invoke-WorkbenchCheck $station 'management/users' $null 403
    $null = Invoke-WorkbenchCheck $station 'management/rules' @{kind='completeness';scope=@{factoryId='SIM';lineId='L2';productModel='CWDM-8CH'};spec=@{requiredChannels=8}} 403
    $orders = @(Invoke-WorkbenchCheck $station 'trace/orders?limit=5' $null 200)
    if (!$orders.Count) { throw 'Run test-device.ps1 first' }
    foreach ($row in $orders) {
        $detail = Invoke-WorkbenchCheck $station "trace/orders/$($row.workOrderId)" $null 200
        $sn = $detail.products[0].productSN
        $history = Invoke-WorkbenchCheck $station "trace/products/${sn}?order=$($row.workOrderId)" $null 200
        if (!$history.history.Count -or @($history.history | Where-Object deviceId -ne 'SIM-03').Count) { throw 'Invalid device scope' }
    }
    $null = Invoke-WorkbenchCheck $admin "management/users/$id/reset-password" @{password=[guid]::NewGuid().ToString('N')} 200
    $null = Invoke-WorkbenchCheck $station 'mgmt/session' $null 401
} finally {
    $null = Invoke-WorkbenchCheck $admin "management/users/$id/disable" @{} 200
}
$null = Invoke-WorkbenchCheck $admin 'mgmt/logout' @{} 200
$null = Invoke-WorkbenchCheck $admin 'mgmt/session' $null 401
Write-Host 'Management login, role checks, device scope, reset and logout passed.'
