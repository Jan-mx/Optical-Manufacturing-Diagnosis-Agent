#requires -Version 7.4
param([Parameter(Mandatory)][guid]$EventId)
. "$PSScriptRoot/common.ps1"
$headers = @{ Authorization = 'Bearer ' + (Get-SimValue 'TIMELINE_TOKEN') }
Invoke-RestMethod -Headers $headers -NoProxy -MaximumRedirection 0 -TimeoutSec 10 -Uri "http://127.0.0.1:5180/api/v1/events/$EventId/timeline" |
    ConvertTo-Json -Depth 10
