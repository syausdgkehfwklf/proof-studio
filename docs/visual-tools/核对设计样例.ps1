# Offline consistency checks for design fixtures only. No service, database or provider.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Read-DesignFile([string]$Name) {
    Get-Content -LiteralPath (Join-Path $PSScriptRoot $Name) -Raw -Encoding utf8 |
        ConvertFrom-Json -AsHashtable -Depth 64
}

function Assert-DesignCase($Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }
}

function ConvertTo-CompactText($Object) {
    ConvertTo-Json -InputObject $Object -Depth 64 -Compress
}

function Copy-Example([string]$Name) {
    Assert-DesignCase ($examples.Contains($Name)) "样例不存在 $Name"
    ConvertFrom-Json -InputObject (ConvertTo-CompactText $examples[$Name]) -AsHashtable
}

function Test-DesignObject($Object) {
    Test-Json -Json (ConvertTo-CompactText $Object) -SchemaFile $schema -ErrorAction SilentlyContinue
}

$schema = Join-Path $PSScriptRoot 'tool.schema.json'
$catalog = Read-DesignFile 'catalog.json'
$examples = Read-DesignFile 'examples.json'
$bounds = Read-DesignFile 'boundary-cases.json'
$lesson = Read-DesignFile '../../backend/pretest/chapter_one.json'
$prior = Read-DesignFile '../pretest/examples.json'
$handoffSchema = Join-Path $PSScriptRoot '../pretest/handoff.schema.json'
$questionMap = @{}
$activities = @($lesson.activities.Values)
foreach ($probe in $lesson.probes) {
    $activities += @($probe.support, $probe.resume, $probe.uncertain)
}
foreach ($activity in $activities) {
    $questionMap[$activity.question_ref] = $activity.activity_id
}
Assert-DesignCase ($catalog.mode -ceq 'simulation' -and $catalog.tools.Count -eq 3) '工具范围变更'
Assert-DesignCase ($catalog.presets.Count -eq 7) '请同步更新样例登记表'
foreach ($p in $catalog.presets.GetEnumerator()) {
    $open = $examples['open-' + $p.Key]
    $preset = $p.Value
    Assert-DesignCase ($open.preset -ceq $p.Key -and $open.tool -ceq $preset.tool -and
        (ConvertTo-CompactText $open.params) -ceq (ConvertTo-CompactText $preset.params)) "调用与登记不符 $($p.Key)"
    $q = $preset.question_ref
    Assert-DesignCase ($questionMap[$q] -ceq $preset.tool -or $catalog.local_questions.Contains($q)) "未知问题 $q"
}
foreach ($q in $catalog.resume_only.GetEnumerator()) {
    Assert-DesignCase ($questionMap[$q.Key] -ceq $q.Value.tool -and
        $catalog.presets[$q.Value.preset].node_id -ceq $q.Value.node_id) '恢复问题的工具或节点不符'
}
$manual = @($activities | Where-Object { -not $catalog.tools.Contains($_.activity_id) } |
    ForEach-Object { $_.activity_id } | Sort-Object -Unique)
Assert-DesignCase (-not (Compare-Object $manual $catalog.no_auto_open)) '无自动工具的活动清单不符'

$seen = @{}
$revisions = @{}
$ops = @()
$actions = 0
$records = 0
foreach ($pair in $examples.GetEnumerator()) {
    $x = $pair.Value
    $name = $pair.Key
    Assert-DesignCase (Test-DesignObject $x) "结构不符 $name"
    if ($x.kind -ceq 'act') {
        $actions++
        $allowed = @($catalog.common) + @($catalog.tools[$x.tool].actions)
        Assert-DesignCase ($allowed -ccontains $x.op.type) "操作未登记 $name"
        $ops += $x.op.type
        Assert-DesignCase (-not $seen.Contains($x.event_id)) "重复事件 $name"
        $seen[$x.event_id] = $true
        $r = $examples[$name + '-record']
        Assert-DesignCase ($r.kind -ceq 'evidence' -and $r.event_id -ceq $x.event_id -and
            $r.tool -ceq $x.tool -and $r.scene_id -ceq $x.scene_id -and
            $r.before -eq $x.expected_revision -and $r.after -eq ($r.before + 1)) "证据错配 $name"
        Assert-DesignCase ($x.expected_revision -eq [int]$revisions[$x.scene_id]) "修订号不连续 $name"
        $revisions[$x.scene_id] = $r.after
    }
    if ($x.kind -ceq 'evidence') {
        $records++
        if ($x.check.type -ceq 'division') {
            $a = $x.check
            Assert-DesignCase ($a.divisor * $a.quotient + $a.remainder -eq $a.value -and
                $a.remainder -lt $a.divisor) "核对记录中的商余数错误 $name"
        }
        if ($x.check.type -ceq 'product') {
            $inputOp = $examples[$name.Substring(0,$name.Length-7)].op
            Assert-DesignCase ($inputOp.left * $inputOp.right -eq $x.check.chosen_product) "记录中的乘积错误 $name"
        }
    }
    if ($x.kind -ceq 'scene') {
        Assert-DesignCase ((ConvertTo-CompactText $x).Length -le 16000 -and
            $x.edition -ceq $catalog.edition -and $x.tool -ceq $catalog.presets[$x.preset].tool -and
            $x.revision -eq [int]$revisions[$x.scene_id]) "场景版本、容量或工具不符 $name"
    }
    if ($x.kind -ceq 'view') {
        Assert-DesignCase ($questionMap[$x.question_ref] -ceq $x.tool -or
            $catalog.local_questions.Contains($x.question_ref)) "未登记显示问题 $name"
    }
}
$allOps = @($catalog.common)
foreach ($info in $catalog.tools.Values) { $allOps += $info.actions }
Assert-DesignCase (-not (Compare-Object $allOps ($ops | Sort-Object -Unique))) '有操作未覆盖'
Assert-DesignCase ($records -eq $actions -and $actions -eq 30) '操作与证据数量不符'

foreach ($case in $bounds.in_range) {
    $obj = Copy-Example $case.base
    foreach ($k in $case.patch.Keys) { $obj.params[$k] = $case.patch[$k] }
    Assert-DesignCase (Test-DesignObject $obj) "范围内样例未通过 $($case.id)"
}
foreach ($case in $bounds.invalid) {
    $obj = Copy-Example $case.base
    $parent = $obj
    $keys = $case.path.Split('.')
    for ($i=0; $i -lt $keys.Length-1; $i++) { $parent = $parent[$keys[$i]] }
    if ($null -eq $case.value) { $parent.Remove($keys[-1]) }
    else { $parent[$keys[-1]] = $case.value }
    Assert-DesignCase (-not (Test-DesignObject $obj)) "结构反例未被拒绝 $($case.id)"
}

foreach ($index in @('H_handoff','G_checkpoint','Q_probe_request','R_probe_result','D_probe_result','T_probe_result')) {
    Assert-DesignCase (Test-Json -Json (ConvertTo-CompactText $prior[$index]) -SchemaFile $handoffSchema) "原交接样例不符 $index"
}
$pause = $examples['c-pause']
$restore = $examples['c-return']
$cp = $prior.G_checkpoint
$req = $prior.Q_probe_request
Assert-DesignCase ($cp.activity_id -ceq $pause.tool -and $cp.node_id -ceq $catalog.presets[$pause.preset].node_id -and
    $req.checkpoint_id -ceq $cp.checkpoint_id -and $req.handoff_id -ceq $prior.H_handoff.message_id -and
    $req.checkpoint_revision -eq $cp.checkpoint_revision -and $req.question_scope_ref -ceq $lesson.probes[0].pool) '原题与短题不符'
Assert-DesignCase ($restore.scene_revision -eq $pause.revision -and $restore.scene_id -ceq $pause.scene_id -and
    $restore.checkpoint_id -ceq $cp.checkpoint_id -and $restore.checkpoint_revision -eq $cp.checkpoint_revision -and
    $restore.result_ref -ceq $prior.R_probe_result.message_id -and $restore.binding_ref -ceq $examples['open-prime-step'].binding_ref) '恢复样例错配'
$branches = @{R='resume'; D='support'; T='uncertain'}
foreach ($key in $branches.Keys) {
    $result = $prior[$key + '_probe_result']
    Assert-DesignCase ($result.next -ceq $branches[$key] -and $result.request_id -ceq $req.message_id -and
        $result.issue_id -ceq $req.issue_id -and $result.checkpoint_id -ceq $cp.checkpoint_id -and
        $result.checkpoint_revision -eq $cp.checkpoint_revision -and
        $questionMap[$result.question_ref] -ceq $result.activity_id) "短题分支不符 $key"
}
Assert-DesignCase ($examples['c-initial'].state.edges.Count -eq 0 -and
    $examples['c-resumed'].question_ref -ceq $prior.R_probe_result.question_ref -and
    $catalog.presets['remainder-4'].question_ref -ceq $prior.D_probe_result.question_ref -and
    $catalog.no_auto_open -ccontains $prior.T_probe_result.activity_id) '分支或初始连线不符'
foreach ($key in @('c-resumed','c-text-view')) {
    Assert-DesignCase ((ConvertTo-CompactText $examples[$key].visible) -ceq (ConvertTo-CompactText $pause.state)) '返回后连线发生变化'
}
# Each mutation stays structurally valid. Compare it to the frozen references only.
$variants = Read-DesignFile 'restore-mismatches.json'
$baseObjects = @{restore=$restore; result=$prior.R_probe_result; scene=$pause}
$anchors = @{
    restore=@{scene_revision=$pause.revision; scene_id=$pause.scene_id;
              binding_ref=$examples['open-prime-step'].binding_ref; checkpoint_id=$cp.checkpoint_id;
              checkpoint_revision=$cp.checkpoint_revision; result_ref=$prior.R_probe_result.message_id}
    result=@{issue_id=$req.issue_id; request_id=$req.message_id; scope_id=$cp.scope_id;
             checkpoint_revision=$cp.checkpoint_revision; review_id=$prior.R_review.review_id}
    scene=@{edition=$catalog.edition}
}
foreach ($case in $variants) {
    $copy = ConvertFrom-Json -InputObject (ConvertTo-CompactText $baseObjects[$case.part]) -AsHashtable
    $expected = $anchors[$case.part][$case.field]
    Assert-DesignCase ($null -ne $expected -and $copy[$case.field] -ceq $expected) "基准资料不一致 $($case.id)"
    $copy[$case.field] = $case.value
    $chosenSchema = if ($case.part -ceq 'result') { $handoffSchema } else { $schema }
    Assert-DesignCase (Test-Json -Json (ConvertTo-CompactText $copy) -SchemaFile $chosenSchema) "错配样例结构不成立 $($case.id)"
    Assert-DesignCase ($copy[$case.field] -cne $expected) "并未形成指定错配 $($case.id)"
}
Write-Output "额外比对 $($variants.Count) 份结构合法但引用或版本不同的恢复材料。"
Write-Output "工具 $($catalog.tools.Count)  预设 $($catalog.presets.Count)  操作类型 $($allOps.Count)"
Write-Output "设计样例 $($examples.Count)  操作与证据配对 $actions  范围内 $($bounds.in_range.Count)  结构反例 $($bounds.invalid.Count)"
Write-Output '已核对原交接样例 6 份、短题分支 3 种。仅核对设计材料。'
