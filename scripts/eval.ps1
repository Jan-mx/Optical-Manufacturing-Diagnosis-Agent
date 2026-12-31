#requires -Version 7.4
[CmdletBinding(DefaultParameterSetName='Run')]
param(
    [switch]$Trace,
    [Parameter(ParameterSetName='Run')][ValidatePattern('^A(0[1-9]|1[0-4])$')][string[]]$Only,
    [Parameter(Mandatory,ParameterSetName='Retry')][guid]$RetryBatch,
    [Parameter(Mandatory,ParameterSetName='Clear')][guid]$ClearBatch,
    [Parameter(Mandatory,ParameterSetName='Private')][switch]$Blind,
    [Parameter(Mandatory,ParameterSetName='Extended')][switch]$Extended,
    [Parameter(Mandatory,ParameterSetName='Retrieval')][switch]$Retrieval
)
. "$PSScriptRoot/common.ps1"
Test-SimContext
$revision = git -C $root rev-parse HEAD
if (git -C $root status --porcelain) { $revision += '-dirty' }
$options = @('run','--rm','--no-deps','-T','-e',"EVAL_REVISION=$revision")
if ($Only) { $options += @('-e', "ONLY_SCENARIO=$(($Only -join ',').ToUpperInvariant())") }
if ($RetryBatch) { $options += @('-e', "RETRY_BATCH=$RetryBatch") }
if ($ClearBatch) { $options += @('-e', "CLEAR_BATCH=$ClearBatch") }
if ($Blind) { $options += @('-e', 'BLIND_SET=1') }
if ($Extended) { $options += @('-e', 'EXTENDED_SET=1') }
$saved = @{}
try {
    if ($Trace) {
        $file = Join-Path $root 'infra/langfuse/.env'
        foreach ($key in 'LANGFUSE_HOST','LANGFUSE_PUBLIC_KEY','LANGFUSE_SECRET_KEY') {
            $saved[$key] = [Environment]::GetEnvironmentVariable($key)
            $line = [IO.File]::ReadAllLines($file) | Where-Object { $_.StartsWith("$key=") }
            if ($key -eq 'LANGFUSE_HOST') { $env:LANGFUSE_HOST = 'http://host.docker.internal:3000' }
            elseif ($line) { [Environment]::SetEnvironmentVariable($key, $line.Substring($key.Length+1)) }
            else { throw "Missing local tracing setting $key" }
        }
    }
    if ($Retrieval) { Invoke-SimCompose @options --entrypoint python eval -m simulation.retrieval }
    else { Invoke-SimCompose @options eval }
} finally {
    foreach ($key in $saved.Keys) { [Environment]::SetEnvironmentVariable($key, $saved[$key]) }
}
