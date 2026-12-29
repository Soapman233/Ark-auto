# Exercise the exact WPF text formatter with anonymous, synthetic audit rows.
$ErrorActionPreference = 'Stop'
$shellDir = Join-Path $PSScriptRoot '../client/shell'
$source = Get-Content -LiteralPath (Join-Path $shellDir 'JointAudit.cs') -Raw -Encoding utf8
$helperLines = Get-Content -LiteralPath (Join-Path $shellDir 'Shell.xaml.cs') -Encoding utf8 |
    Where-Object { $_ -match '^    static (string|string\[\]|bool) (Val|Values|Flag)\(' }
$begin = $source.IndexOf('    static string AuditSummary(')
$end = $source.IndexOf('    void AddJointAudit(')
if ($begin -lt 0 -or $end -le $begin -or $helperLines.Count -ne 3) { throw 'Missing audit formatter' }
Add-Type -TypeDefinition @"
#nullable enable
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
public static class AuditDisplayCheck {
    $($helperLines -join [Environment]::NewLine)
    $($source.Substring($begin,$end-$begin))
    public static string Summary(string json) => AuditSummary(JsonNode.Parse(json)!.AsObject());
}
"@
$rows = @(
    @{round=5; readyRequests=0; flags=@('readyCount','readyReceipt'); prepCutoffs=1},
    @{round=9; readyRequests=0; flags=@('readyCount','readyReceipt'); prepCutoffs=0}
)
$doc = @{rounds=$rows; flags=@('prepCutoff'); cutoffs=1}
function Get-AuditTestText {
    return [AuditDisplayCheck]::Summary(($doc | ConvertTo-Json -Compress -Depth 6))
}
$text = Get-AuditTestText
if (!$text.Contains('第 5 回合整备超时，未记录到就绪请求 · 第 9 回合未记录到就绪请求')) {
    throw $text
}
$rows[0].prepCutoffs=0
$rows[1].prepCutoffs=1
$text = Get-AuditTestText
if (!$text.Contains('第 5 回合未记录到就绪请求 · 第 9 回合整备超时，未记录到就绪请求')) {
    throw $text
}
$doc.rounds=@(@{round=3; readyUnverified=1; flags=@('readyReceipt')})
$text = Get-AuditTestText
if (!$text.Contains('第 3 回合就绪结果未确认') -or !$text.Contains('回合未核实') -or $text.Contains('第 3 回合整备超时')) {
    throw $text
}
$doc=@{rounds=@(@{round=15; readyRequests=1; flags=@('lateReady','missingReadyProof')})}
$text = Get-AuditTestText
if (!$text.Contains('第 15 回合就绪超出计时预算，缺少同轮就绪凭据')) { throw $text }
$doc=@{accepted=$true; rounds=@(@{round=1; readyRequests=1; readyReceipt=$true; flags=@()})}
$text = Get-AuditTestText
if (!$text.StartsWith('本局稳定性通过') -or $text.Contains('第 1 回合')) { throw $text }
$doc=@{rounds=@();tacticTimes=@(@{round=9;throughConfirmMs=1381;remainingMs=5618})}
$text = Get-AuditTestText
if (!$text.Contains('第 9 回合从读牌到提交确认 1381 毫秒，战术倒计时估算剩余 5618 毫秒')) { throw $text }
$doc.flags=@('tacticCounts')
$text = Get-AuditTestText
if ($text.Contains('1381') -or !$text.Contains('战术选择次数')) { throw $text }
$doc.flags=@('tacticChain')
$text = Get-AuditTestText
if ($text.Contains('1381') -or !$text.Contains('任务回执')) { throw $text }
'PASS 8 audit display checks'
