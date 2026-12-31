#requires -Version 7.4
. "$PSScriptRoot/common.ps1"
Test-SimContext
function Invoke-RuleCheck($token,$path,$body,[int[]]$expected=@(200)) {
    $options=@{Uri="http://127.0.0.1:5183/api/v1/$path";SkipHttpErrorCheck=$true;NoProxy=$true;TimeoutSec=12}
    if ($token) {$options.Headers=@{Authorization="Bearer $token"}}
    if ($null -ne $body) {
        $options.Method='POST'
        $options.Body=$body | ConvertTo-Json -Depth 8
        $options.ContentType='application/json'
    }
    $r=Invoke-WebRequest @options
    if ($r.StatusCode -notin $expected) {throw "$path returned $($r.StatusCode), expected $expected"}
    if ($r.Content) {return ($r.Content | ConvertFrom-Json)}
}
$null=Invoke-RuleCheck $null 'rules' $null 401
$admin=(Invoke-RuleCheck $null 'auth/login' @{username='admin';password=(Get-SimValue 'MGMT_ADMIN_PASSWORD')}).token
$tag=[guid]::NewGuid().ToString('N').Substring(0,10)
$login=@{username="quality-$tag";password=[guid]::NewGuid().ToString('N')}
$user=Invoke-RuleCheck $admin 'users' ($login+@{role='quality_engineer';factoryId='SIM';lineId='L2';deviceIds=@()}) 201
try {
    $quality=(Invoke-RuleCheck $null 'auth/login' $login).token
    $spec=@{channel=1;low=0.5;high=1.0;unit='dB'}
    $draft=@{kind='channel_limit';scope=@{factoryId='SIM';lineId='L2';productModel="CWDM-$tag"};spec=$spec}
    $null=Invoke-RuleCheck $admin 'rules' ($draft+@{unexpected=1}) 422
    foreach($v in 1,2) {
        $draft.spec.high=$v
        $id=(Invoke-RuleCheck $admin 'rules' $draft).ruleId
        if($v -eq 1){$first=$id}
        $null=Invoke-RuleCheck $admin "rules/$id/submit" @{}
        $null=Invoke-RuleCheck $admin "rules/$id/approve" @{} 403
        $null=Invoke-RuleCheck $quality "rules/$id/approve" @{}
        $row=Invoke-RuleCheck $quality "rules/$id/publish" @{}
        if($row.status -ne 'active' -or $row.version -ne $v){throw 'Incorrect published version'}
        $null=Invoke-RuleCheck $quality "rules/$id/publish" @{} 409
    }
    foreach($value in 0.8,2.2){
        $result=Invoke-RuleCheck $quality 'rules/evaluate' @{spec=$spec;sample=@{readings=@(@{channel=1;value=$value})}}
        if(($result.result -eq 'PASS') -ne ($value -lt 2)){throw 'Incorrect evaluation'}
    }
    $rollback=Invoke-RuleCheck $quality "rules/$first/rollback" @{}
    if($rollback.status -ne 'draft' -or $rollback.supersedes -ne $id -or $rollback.version -ne 3 -or $rollback.spec.high -ne 1){throw 'Invalid rollback draft'}
    $rid=$rollback.ruleId
    $null=Invoke-RuleCheck $quality "rules/$rid/submit" @{}
    $null=Invoke-RuleCheck $admin "rules/$rid/approve" @{}
    $null=Invoke-RuleCheck $admin "rules/$rid/publish" @{}
    $old=Invoke-RuleCheck $quality "rules/$id" $null
    if($old.rule.status -ne 'retired' -or $old.events.Count -lt 5){throw 'Invalid audit history'}
    Write-Host 'Rule validation, review separation, trial, publication, rollback and audit passed.'
} finally {
    $null=Invoke-RuleCheck $admin "users/$($user.userId)/disable" @{}
    $null=Invoke-RuleCheck $admin 'auth/logout' @{}
}
