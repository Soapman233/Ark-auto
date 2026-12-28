#requires -Version 7.4
using namespace Microsoft.CodeAnalysis
using namespace Microsoft.CodeAnalysis.CSharp
using namespace Microsoft.CodeAnalysis.CSharp.Syntax
using namespace System.Collections.Generic

# Extract the production methods, not the window constructor or the controller.
# Compilation and dispatch use the PowerShell host's Roslyn and runtime in memory.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$shellDir = Join-Path $PSScriptRoot '../client/shell'
$include = [ordered]@{
    'Shell.xaml.cs' = @('Val','Flag','Words','Values','Id','Buttons','StartClick','UpdateStatus','ReverseMetrics','SessionMetrics')
    'JointBriefing.cs' = @('WaitJointClick','RenderJoint')
    'SupplySamples.cs' = @('TryHandoffSample','StopHandoffSample')
    'TrainingView.cs' = @('StartLesson')
    'Appearance.cs' = @('AfterSettlement')
    'Pages.cs' = @('HistoryNotice')
    'RecoveryNotice.cs' = @('*')
}
$members = [List[string]]::new()
$hashes = [ordered]@{}
foreach ($file in $include.Keys) {
    $source = [IO.File]::ReadAllText((Join-Path $shellDir $file))
    $root = [CSharpSyntaxTree]::ParseText($source).GetRoot()
    $classes = @($root.DescendantNodes() | Where-Object { $_ -is [ClassDeclarationSyntax] -and $_.Identifier.ValueText -ceq 'Shell' })
    if ($classes.Count -ne 1) { throw "Expected one Shell declaration in $file" }
    foreach ($name in $include[$file]) {
        $selected = @($classes[0].Members | Where-Object {
            $name -eq '*' -or ($_ -is [MethodDeclarationSyntax] -and $_.Identifier.ValueText -ceq $name)
        })
        if (!$selected.Count -or ($name -ne '*' -and $selected.Count -ne 1)) {
            throw "Missing or ambiguous Shell method $file $name"
        }
        foreach ($node in $selected) { $members.Add($node.ToString()) }
    }
    $hashes[$file] = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($source)))
}
$fixture = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'desktop_recovery_notice.cs.in'))
# The dialog is simulated. StartClick, polling, FinishRun and the sample UI are the shipping methods.
$members.Add(@'
    public static string[] RunAttachTests(){
        var checks=new List<string>();
        foreach(var variant in new[]{"confirmed","off","squad","before-first","lost","unverified","missing-active",
            "changed","failed-poll","other-entry","other-session","stopped","replay","changed-port","failed-start"}){
            void Check(string what,bool ok){
                string key="attach/"+variant+"/"+what;
                if(!ok)throw new Exception(key);
                checks.Add(key);
            }
            var ui=new Shell{Device="adb",target="127.0.0.1:16384",captureAfterSupply=true};
            ui.live=new JsonObject{["ready"]=true,["mode"]="joint",["modeId"]="mode_multi_funny",
                ["stageId"]="act3autochess_m01",["commander"]="band_jesica",["round"]=3};
            ui.duringDialog=()=>{
                Check("default-off",!ui.captureAfterSupply);
                ui.captureAfterSupply=variant!="off";
                ui.squad10=variant=="squad";
            };
            if(variant=="unverified")ui.startResult["unverified"]=true;
            if(variant=="missing-active")ui.startResult.Remove("active");
            if(variant=="failed-start")ui.failStart=true;
            ui.StartFixture();
            var p=ui.startPayload!;
            Check("consent",Flag(p,"captureAfterSupply")==(variant!="off")&&Flag(p,"squad10")==(variant=="squad"));
            Check("snapshot",variant=="off"?!p.ContainsKey("captureContext"):
                p["captureContext"] is JsonObject {Count:4} c&&Val(c,"commander")=="band_jesica"&&
                Val(c,"round")=="3"&&Val(c,"modeId")=="mode_multi_funny"&&Val(c,"stageId")=="act3autochess_m01");
            if(variant=="failed-start"){
                Check("cleared",!ui.captureAfterSupply&&!ui.running&&ui.control.samples==0);
                continue;
            }
            ui.control.permitted=true;
            if(variant=="before-first")ui.Tick(ui.startResult);
            if(variant=="failed-poll")ui.Tick(new JsonObject());
            if(variant=="lost"||variant=="changed"){
                var active=SupplyRow("running","正在整备",true);
                if(variant=="changed")active["buildId"]="other";
                ui.Tick(active);
                if(variant=="lost"){
                    Check("observed",ui.captureAfterSupply);
                    ui.Tick(ui.startResult);
                }
            }
            var row=SupplyRow();
            row["start"]=variant=="other-entry"?"jointBriefing":"attach";
            row["attachedRound"]=3;row["equipmentAfterRound"]=8;row["round"]=8;
            if(variant=="other-session")row["session"]="other";
            if(variant=="stopped")ui.StartFixture();
            if(variant=="replay")ui.Replay=true;
            if(variant=="changed-port")ui.port="16416";
            ui.Tick(row);ui.Tick(row);
            bool expected=variant is "confirmed" or "squad" or "before-first";
            Check("once",ui.control.samples==(expected?1:0)&&!ui.running&&!ui.captureAfterSupply);
        }
        return checks.ToArray();
    }
'@)
$code = $fixture.Replace('// INSERT_SHELL_METHODS', ($members -join [Environment]::NewLine))
$trees = [SyntaxTree[]]@([CSharpSyntaxTree]::ParseText($code))
$refs = [List[MetadataReference]]::new()
$runtimeDir = [IO.Path]::GetDirectoryName([object].Assembly.Location)
foreach ($assembly in 'System.Private.CoreLib','System.Runtime','System.Collections','System.Linq','System.Text.Json','System.Memory') {
    $refs.Add([MetadataReference]::CreateFromFile((Join-Path $runtimeDir "$assembly.dll")))
}
$options = [CSharpCompilationOptions]::new([OutputKind]::DynamicallyLinkedLibrary).WithConcurrentBuild($false).WithNullableContextOptions([NullableContextOptions]::Enable)
$test = [CSharpCompilation]::Create('RecoveryNotice'+[guid]::NewGuid().ToString('N'),$trees,$refs,$options)
$buffer = [IO.MemoryStream]::new()
try {
    $emitted = $test.Emit($buffer)
    if (!$emitted.Success) {
        $errors = $emitted.Diagnostics | Where-Object Severity -eq Error | Select-Object -First 12
        throw ($errors -join [Environment]::NewLine)
    }
    $type = [Reflection.Assembly]::Load($buffer.ToArray()).GetType('ArkAuto.Shell')
    $cases = $type.GetMethod('RunTests').Invoke($null,$null)
    $cases += $type.GetMethod('RunAttachTests').Invoke($null,$null)
} finally {
    $buffer.Dispose()
}
[ordered]@{
    mode = 'in-memory Shell methods with simulated controller, UI, and timer'
    checks = $cases.Length
    cases = $cases
    sourceSha256 = $hashes
} | ConvertTo-Json -Depth 5
