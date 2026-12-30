#requires -Version 7.4
param(
    [ValidateSet('SIM-01','SIM-02')][string]$Device = 'SIM-01',
    [switch]$Offline
)
. "$PSScriptRoot/common.ps1"
if (!$IsWindows) { throw 'The WPF simulation runs on Windows.' }
Initialize-SimEnvironment
$project = Join-Path $root 'apps/Station/Station.csproj'
dotnet build $project -c Release -p:RestoreLockedMode=true
$key = if ($Device -eq 'SIM-01') { 'STATION_ONE_TOKEN' } else { 'STATION_TWO_TOKEN' }
$binary = Join-Path $root 'apps/Station/bin/Release/net10.0-windows/Station.exe'
Start-Process -FilePath $binary -WorkingDirectory $root -Environment @{
    OMDA_DEVICE = $Device
    OMDA_OFFLINE = [int]$Offline.IsPresent
    OMDA_TOKEN = Get-SimValue $key
}
