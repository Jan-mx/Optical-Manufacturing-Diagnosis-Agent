#requires -Version 7.4
# Verifies the knowledge index: scoped retrieval, citations, permission isolation.
# Run after start.ps1. Index idempotency is asserted by start.ps1 reusing the generation.
. "$PSScriptRoot/common.ps1"
$ErrorActionPreference = 'Stop'
$api = 'http://127.0.0.1:5182/api/v1'
$session = [Microsoft.PowerShell.Commands.WebRequestSession]::new()
$headers = @{ 'X-OMDA-Client' = 'workbench' }
$null = Invoke-RestMethod "$api/scopes" -WebSession $session -NoProxy

function Search($body) {
    Invoke-RestMethod "$api/knowledge/search" -Method Post -Body ($body | ConvertTo-Json) `
        -ContentType 'application/json; charset=utf-8' -Headers $headers -WebSession $session -NoProxy
}

$facets = Invoke-RestMethod "$api/knowledge/facets" -WebSession $session -NoProxy
if ($facets.device_model -notcontains 'OPM-100' -or $facets.device_model -notcontains 'OPM-200') {
    throw 'Facets missing the two simulated instrument models.'
}

$a = Search @{ query = 'E101'; device_model = 'OPM-100' }
if ($a.status -ne 'ok' -or !$a.hits.Count) { throw 'E101/OPM-100 did not match.' }
if (@($a.hits | Where-Object device_model -ne 'OPM-100').Count) { throw 'Cross-model knowledge leaked.' }
$first = $a.hits[0]
$detail = Invoke-RestMethod ("$api/knowledge/chapters/" + [uri]::EscapeDataString($first.chunk_id) +
    "?version=" + $a.index_version) -WebSession $session -NoProxy
if ($detail.text -ne $first.text -or $detail.line_start -ne $first.line_start) { throw 'Citation drifted.' }

$b = Search @{ query = 'E101'; device_model = 'OPM-200' }
if ($b.status -ne 'ok' -or @($b.hits | Where-Object device_model -ne 'OPM-200').Count) { throw 'E101/OPM-200 mismatch.' }
$c = Search @{ query = 'E101' }
if ($c.status -ne 'clarify') { throw 'Ambiguous error code did not ask for a model.' }
$d = Search @{ query = 'SPEC1 奇数通道 阈值'; category = 'standard' }
if ($d.status -ne 'ok' -or @($d.hits | Where-Object category -ne 'standard').Count) { throw 'Standard filter failed.' }

$foreign = Invoke-WebRequest "$api/knowledge/facets" -SkipHttpErrorCheck -NoProxy
if ($foreign.StatusCode -ne 401) { throw 'Anonymous knowledge access allowed.' }

Write-Host 'Knowledge retrieval, scope isolation and citation checks passed.'
