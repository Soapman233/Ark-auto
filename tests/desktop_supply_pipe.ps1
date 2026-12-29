#requires -Version 7.5
using namespace Microsoft.CodeAnalysis
using namespace Microsoft.CodeAnalysis.CSharp
using namespace Microsoft.CodeAnalysis.CSharp.Syntax
using namespace System.Collections.Generic

# Use the shipping pipe, process and file locks with a synthetic frame source only.
param([string] $Python=(Get-Command python.exe -ErrorAction Stop).Source)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
if (!$IsWindows) {throw 'Windows is required'}
$root=Split-Path -Parent $PSScriptRoot
function Get-SampleMembers([string]$file) {
    $tree=[CSharpSyntaxTree]::ParseText([IO.File]::ReadAllText("$root/client/shell/$file"))
    ($tree.GetRoot().DescendantNodes() | Where-Object {
        $_ -is [ClassDeclarationSyntax] -and $_.Identifier.ValueText -ceq 'Controller'
    }).Members
}
$sample=(Get-SampleMembers 'SupplySamples.cs') -join [Environment]::NewLine
$capture=((Get-SampleMembers 'Controller.cs') | Where-Object {
    $_ -is [MethodDeclarationSyntax] -and $_.Identifier.ValueText -cin 'Locks','TakeCapture'
}) -join [Environment]::NewLine
$locks=((Get-SampleMembers 'SupplyReview.cs') | Where-Object {
    $_ -is [FieldDeclarationSyntax] -or
    $_.Identifier.ValueText -cin 'SupplyExitedLocked','BeginSupply','EndSupply','FinishSupplyProcess'
}) -join [Environment]::NewLine
$fixture=@'
#nullable enable
using System;
using System.IO;
using System.Diagnostics;
using System.Text;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;

namespace ArkAuto;
public sealed class SamplePipeFixture(string root,string python)
{
    bool smoke=false, Equipped=true, CatalogOnly=false, probing=false, launching=false;
    object? worker=null;
    object? verified {get;set;}
    const string session="20261227-124500-0abcde";
    string RunDir=>Path.Combine(root,"runs","desktop",session);
    string Marker(string device)=>Path.Combine(root,".runtime",device=="pc"?"STOP-PC":"STOP-MUMU");
    SupplyHandoff? pendingCapture;
    bool stopping=false;
    // CAPTURE
    // SAMPLE
    // LOCKS
    public async Task<string> Run(string scenario)
    {
        if(scenario=="normal"){
            var row=new JsonObject{["finished"]=false,["readOnly"]=true,["verifiedLive"]=false,["deviceInputs"]=0,
                ["elapsedMs"]=50,["reads"]=1,["recorded"]=1,["saved"]=1};
            if(SampleRecord(row,0,0,0,"id")!=(1,50))throw new Exception("Initial record");
            row["recorded"]=2;row["reads"]=2;row["elapsedMs"]=600;
            if(SampleRecord(row,1,1,50,"id")!=(1,600))throw new Exception("Repeated image");
            row["finished"]=true;row["reads"]=3;row["message"]="interrupted";row["provenance"]=new JsonObject();
            if(SampleRecord(row,1,2,600,"id")!=(1,600))throw new Exception("Discarded last read");
            foreach(var (key,bad) in new (string,JsonNode?)[]{
                    ("saved",2),("saved",0),("recorded",1),("reads",4),("deviceInputs",1),("verifiedLive",true),
                    ("readOnly",false),("elapsedMs",599),("finished",null),("provenance",null)}){
                var altered=row.DeepClone().AsObject();altered[key]=bad;
                try{SampleRecord(altered,1,2,600,"id");throw new Exception($"Accepted changed {key}");}
                catch(IOException ex) when(ex.Message.Contains("进度不一致")){}
            }
            try{
                var failed=new JsonObject{["finished"]=true,["message"]="startup",["saved"]=0};
                SampleRecord(failed,1,2,600,"id");throw new Exception("Lost manifest reported as no images");
            }catch(IOException ex) when(ex.Message.Contains("进度不一致")){}
        }
        var marker=Marker("adb");
        var run=RunDir;
        Directory.CreateDirectory(run);
        Directory.CreateDirectory(Path.GetDirectoryName(marker)!);
        bool attach=scenario.StartsWith("attach-",StringComparison.Ordinal);
        bool squad=scenario is "attach-squad" or "attach-bad-model";
        int initial=scenario switch {"attach-first"=>1,"attach-second"=>2,"attach-eighth"=>8,_=>3};
        int after=scenario switch {"attach-first" or "attach-second" or "attach-old-round"=>2,
            "attach-wrong-round"=>4,"attach-late"=>9,_=>8};
        if(scenario is not ("absent" or "transient" or "attach-normal"))File.WriteAllText(marker,"old");
        var request=new JsonObject{["session"]=session,["mode"]="joint",["device"]="adb",
            ["start"]="jointBriefing",["token"]="127.0.0.1:16384",["clientVersion"]="v0.7.0",["buildId"]="test"};
        if(attach){
            request.Remove("start");
            request["modeId"]="mode_multi_funny";request["stageId"]="act3autochess_m01";
            request["round"]=initial;request["commander"]=squad?"band_jesica":"band_siracusa";
            request["style"]=squad?"leithanien":"sargon";
            if(squad)request["squad10"]=true;
        }
        var original=StopIdentity.Read(marker);
        pendingCapture=SupplyHandoff.Arm(true,request,72,original)??throw new Exception("Bad request");
        var prior=Path.Combine(run,"prior-stop");
        if(original!=null)File.Move(marker,prior);
        worker=new object();
        bool transient=scenario is "transient" or "transient-restored" or "transient-local"
            or "attach-transient" or "attach-transient-local";
        var pulse=scenario is "transient-local" or "attach-transient-local"?Path.Combine(run,"STOP"):marker;
        if(transient)File.WriteAllText(pulse,"external");
        Locks();
        if(transient)File.Delete(pulse);
        if(original!=null)File.Move(prior,marker);
        worker=null;
        Locks();
        if(StopIdentity.Read(marker)!=original)throw new Exception("Original marker changed");
        var status=request.DeepClone().AsObject();
        status["active"]=false;status["pid"]=72;status["commander"]="band_bonus";
        status["state"]="error";status["modeId"]="mode_multi_funny";status["waitingBriefing"]=false;
        status["supplyPicks"]=0;status["supplyHandoffs"]=0;
        status["equipmentStopMs"]=DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()-
            (scenario=="attach-expiry-in-pipe"?6500:0);
        status["message"]="道具补给未核实本人回合，未点击，请手动接手选择并确认到账";
        if(attach){
            status.Remove("waitingBriefing");status.Remove("token");status.Remove("squad10");
            status["start"]="attach";status["commander"]=request["commander"]!.DeepClone();
            status["attachedRound"]=initial;status["equipmentAfterRound"]=after;
            status["round"]=after;
            if(squad){
                status["squad10Enabled"]=true;
                status["squad10Sha256"]=scenario=="attach-bad-model"?new string('0',64):SupplyHandoff.Squad10Hash;
            }
        }
        var ticket=TakeCapture(status);
        if(transient||scenario is "attach-old-round" or "attach-bad-model" or "attach-wrong-round" or "attach-late"){
            if(ticket!=null||TakeCapture(status)!=null||File.Exists(Path.Combine(root,"source-called")))
                throw new Exception("Rejected handoff reached the source or retained its permit");
            return new JsonObject{["scenario"]=scenario,["sourceOpened"]=false,["firstMs"]=-1,
                ["elapsedMs"]=0,["rejected"]=true,["beforeStart"]=true}.ToJsonString();
        }
        if(ticket==null||TakeCapture(status)!=null)throw new Exception("Bad or reusable permit");
        var timer=Stopwatch.StartNew();
        long first=-1;
        bool rejected=false;
        int saved=-1;
        try {
            var output=await SampleSupply((n,ms)=>{
                if(n==1&&first<0){
                    first=timer.ElapsedMilliseconds;
                    StopSampling();
                }
            },scenario=="manual"?null:ticket);
            saved=output["saved"]!.GetValue<int>();
            if(output["readOnly"]!.GetValue<bool>()!=true||output["deviceInputs"]!.GetValue<int>()!=0)
                throw new Exception("Unexpected device activity");
        }catch(IOException ex){
            if(scenario=="attach-expiry-in-pipe"&&!ex.Message.Contains("补给回执已过期"))throw;
            if(scenario=="attach-timeout"&&!ex.Message.Contains("只读采样超时"))throw;
            rejected=true;
        }
        if(scenario is "attach-timeout" or "attach-expiry-in-pipe"){
            if(!File.Exists(Path.Combine(root,"waiting"))||TakeCapture(status)!=null)
                throw new Exception("Timed handoff never reached the pipe or restored the permit");
        }
        bool called=File.Exists(Path.Combine(root,"source-called"));
        bool expected=scenario is "normal" or "absent" or "manual" or "attach-normal" or "attach-squad"
            or "attach-first" or "attach-second" or "attach-eighth";
        if(called!=expected||rejected==expected||probing||supplyDone!=null||unconfirmedSupply!=null||
           expected&&(saved!=1||first<0)||!expected&&first>=0)
            throw new Exception($"Unexpected handoff {scenario}: {called} {rejected} {saved} {first}");
        return new JsonObject{["scenario"]=scenario,["sourceOpened"]=called,["firstMs"]=first,
            ["elapsedMs"]=timer.ElapsedMilliseconds,["rejected"]=rejected}.ToJsonString();
    }
}
'@
$shim=@'
from pathlib import Path
import os, sys, types
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'tools'))
os.environ['LOCALAPPDATA']=str(root/'data')
probe=types.ModuleType("desktop_probe")
def deny():
    raise AssertionError("ADB calls prohibited")
probe.ROOT,probe.existing_adb,probe.find_adb=root,deny,deny
sys.modules["desktop_probe"]=probe
import synthetic_capture as cap
scenario=root.name
class Fake:
    def __init__(self):
        (root/'source-called').touch()
    def __call__(self, cmd):
        if cmd==cap.FOCUS:
            return b'mCurrentFocus=Window{1a u0 com.hypergryph.arknights/game}'
        assert cmd==cap.FRAME
        return b'synthetic'
original=cap.emit
def emit(row):
    if row.get('awaitingPermit'):
        if scenario in ('attach-timeout','attach-expiry-in-pipe'):
            import time
            (root/'waiting').touch()
            time.sleep(5.6 if scenario=='attach-timeout' else 1.7)
        if scenario=='changed':
            (root/'.runtime/STOP-MUMU').write_bytes(b'new')
        if scenario=='stopped':
            (root/'runs/desktop'/row['session']/'STOP').touch()
        if scenario=='foreign':
            row['session']='other'
        if scenario=='stale':
            row['sample']='other'
        if scenario=='unexpected':
            row=dict(finished=True,saved=0)
    original(row)
cap.LocalReader=Fake
cap.validated_size=lambda data:(1280,720)
cap.emit=emit
cap.main()
'@
$dir=New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ('ark-pipe-'+[guid]::NewGuid().ToString('N')))
try {
    # Keep StopIdentity private to this assembly so independent tests in one host
    # can compile other projections of the same production code.
    $trees=[List[SyntaxTree]]::new()
    foreach ($file in 'SupplyHandoff.cs','StopIdentity.cs','StopPermit.cs'){
        $trees.Add([CSharpSyntaxTree]::ParseText([IO.File]::ReadAllText("$root/client/shell/$file")))
    }
    $trees.Add([CSharpSyntaxTree]::ParseText($fixture.Replace('// SAMPLE',$sample).Replace('// LOCKS',$locks).Replace('// CAPTURE',$capture)))
    $refs=[List[MetadataReference]]::new()
    $runtime=[IO.Path]::GetDirectoryName([object].Assembly.Location)
    foreach ($lib in 'System.Private.CoreLib','System.Runtime','System.Collections','System.Text.Json','System.Memory',
        'System.Runtime.InteropServices','System.Security.Cryptography','System.ComponentModel','System.ComponentModel.Primitives',
        'System.ComponentModel.TypeConverter','System.Text.RegularExpressions','System.Diagnostics.Process','System.Threading',
        'System.Console','Microsoft.Win32.Primitives','System.IO.Pipes') {
        $refs.Add([MetadataReference]::CreateFromFile("$runtime/$lib.dll"))
    }
    $opts=[CSharpCompilationOptions]::new([OutputKind]::DynamicallyLinkedLibrary).WithConcurrentBuild($false).WithNullableContextOptions([NullableContextOptions]::Enable)
    $build=[CSharpCompilation]::Create('SamplePipe'+[guid]::NewGuid().ToString('N'),$trees,$refs,$opts)
    $buffer=[IO.MemoryStream]::new()
    try {
        $compiled=$build.Emit($buffer)
        if(!$compiled.Success){throw (($compiled.Diagnostics | Where-Object Severity -eq Error) -join [Environment]::NewLine)}
        $fixtureType=[Reflection.Assembly]::Load($buffer.ToArray()).GetType('ArkAuto.SamplePipeFixture')
    } finally {$buffer.Dispose()}
    $events=foreach ($scenario in 'normal','manual','absent','changed','stopped','foreign','stale','unexpected',
                                  'transient','transient-restored','transient-local',
                                  'attach-normal','attach-squad','attach-transient','attach-transient-local',
                                  'attach-old-round','attach-bad-model','attach-first','attach-second',
                                  'attach-eighth','attach-wrong-round','attach-late',
                                  'attach-expiry-in-pipe','attach-timeout'){
        $case=Join-Path $dir.FullName $scenario
        $null=New-Item -ItemType Directory -Path "$case/tools" -Force
        Copy-Item -LiteralPath "$root/tools/desktop_supply_capture.py" -Destination "$case/tools/synthetic_capture.py"
        Copy-Item -LiteralPath "$root/tools/desktop_control.py" -Destination "$case/tools/desktop_control.py"
        $shim | Set-Content -LiteralPath "$case/tools/desktop_supply_capture.py" -Encoding utf8
        $test=$fixtureType.GetConstructors()[0].Invoke([object[]]@([string]$case,[string]$Python))
        $test.Run($scenario).GetAwaiter().GetResult() | ConvertFrom-Json
    }
    [ordered]@{ offline=$true; synthetic=$true; deviceInputs=0; events=$events } | ConvertTo-Json -Depth 4
} finally {
    $parent=[IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')
    if ($dir.Parent.FullName.TrimEnd('\') -eq $parent -and $dir.Name -cmatch '^ark-pipe-[0-9a-f]{32}$' -and
        (Resolve-Path -LiteralPath $dir.FullName).Path -eq $dir.FullName) {
        Remove-Item -LiteralPath $dir.FullName -Recurse -Force
    }
}
