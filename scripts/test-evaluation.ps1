#requires -Version 7.4
. "$PSScriptRoot/common.ps1"
Test-SimContext
$api = 'http://127.0.0.1:5182/api/v1'
$uri = "$api/evaluation/runs"
if ((Invoke-WebRequest $uri -NoProxy -SkipHttpErrorCheck).StatusCode -ne 401) { throw 'Anonymous evaluation access' }
$null = Invoke-RestMethod "$api/scopes" -SessionVariable session -NoProxy
$current = Invoke-RestMethod $uri -WebSession $session -NoProxy
if (!$current.batchId -or $current.summary.scenarios -ne 14 -or $current.runs.Count -ne 14 -or
    $current.summary.assertionsFailed -ne 0 -or $current.summary.fixtureErrors -ne 0 -or
    @($current.runs | Where-Object { $_.status -ne 'completed' -or !$_.traceId }).Count) {
    throw 'Run a successful core batch before checking the workbench.'
}
$selected = Invoke-RestMethod "${uri}?batchId=$($current.batchId)" -WebSession $session -NoProxy
if (Compare-Object $current.runs.runId $selected.runs.runId) { throw 'Batch isolation failure' }
if ((Invoke-WebRequest "${uri}?batchId=bad" -WebSession $session -SkipHttpErrorCheck -NoProxy).StatusCode -ne 400) {
    throw 'Invalid batch identifier accepted'
}
@'
import os, psycopg
if "EVAL_PASSWORD" in os.environ:
    raise RuntimeError("unexpected runner credential")
with psycopg.connect(host="postgres", dbname="omda_eval", user="eval_reader",
                     password=os.environ["EVAL_READER_PASSWORD"]) as db:
    for column in ("report", "config"):
        table = "runs" if column == "report" else "batches"
        allowed = db.execute("SELECT has_column_privilege(%s,%s,'SELECT')", ("eval."+table,column)).fetchone()[0]
        if allowed:
            raise RuntimeError("protected column exposed")
    for table in ("runs", "run_truth", "ground_truth", "artifacts", "injections", "assertions"):
        if db.execute("SELECT has_any_column_privilege(%s,'SELECT')", ("eval."+table,)).fetchone()[0]:
            raise RuntimeError("protected evaluation table exposed")
    if db.execute("SELECT has_table_privilege('eval.runs','INSERT')").fetchone()[0]:
        raise RuntimeError("write privilege exposed")
'@ | docker compose --project-name omda-sim --project-directory $root --env-file $envFile -f (Join-Path $root 'compose.yaml') exec -T diagnosis python -
Write-Host 'Evaluation batch, authentication and protected columns verified.'
