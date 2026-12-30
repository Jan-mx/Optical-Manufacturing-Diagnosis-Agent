#requires -Version 7.2
. "$PSScriptRoot/common.ps1"
Test-SimContext
Invoke-SimCompose down
