#requires -Version 7.5
using namespace Microsoft.CodeAnalysis
using namespace Microsoft.CodeAnalysis.CSharp
using namespace Microsoft.CodeAnalysis.CSharp.Syntax
using namespace System.Collections.Generic
# Exercise confirmation and async re-probe together. Device probe and worker
# creation are deliberately unreachable. Only JSON fixtures cross the boundary.
$ErrorActionPreference='Stop'
$src=Join-Path $PSScriptRoot '../client/shell'
$tree=[CSharpSyntaxTree]::ParseText([IO.File]::ReadAllText("$src/Controller.cs"))
$names='Launch','CanOfferCapture','CheckCaptureRequest','KnownPreparation','CanCaptureSupply',
    'PcClockIssue','RequirePcTime','BindPcTime',
    'MatchesCaptureContext','SessionRequest','ValidTarget','ReverseAvailable','BindSquad10','Squad10Issue'
$methods=@($tree.GetRoot().DescendantNodes() | Where-Object {
    $_ -is [MethodDeclarationSyntax] -and $_.Identifier.ValueText -cin $names
})
if ($methods.Count -ne $names.Count) {throw 'Incomplete launch methods'}
$fixture=@'
#nullable enable
using System;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Linq;
namespace ArkAuto;
public sealed class OfflineLaunch {
    const string JointToken="127.0.0.1:16384";
    bool Equipped=true,probing=false,launching=false,Squad10Ready=true;
    bool SquadFiles()=>true;
    bool AllianceFiles()=>false;
    bool AllianceAvailable(JsonObject? data)=>false;
    object? worker=null;
    static class Strategy { internal static string StandardIssue(string? mode,string? style)=>""; }
    static class Program {
        internal const string Version="fixture";
        internal static string BuildId(string root)=>"build";
        internal static string FindRoot()=>"";
    }
    JsonObject pool=new(){["bands"]=new JsonObject{["band_jesica"]=true,["band_bonus"]=true}};
    JsonObject? verified;
    JsonObject current=new();
    long seen;
    int probes, starts;
    string change="";
    async Task<JsonObject> Probe(string[] args) {
        if(!args.SequenceEqual(new[]{"--device","adb","--token",JointToken}))throw new Exception("wrong target");
        probes++;
        await Task.Yield();
        if(change=="stop")verified=null;
        if(change=="replace")verified=verified!.DeepClone().AsObject();
        if(change=="expire")seen-=90001;
        return current;
    }
    JsonObject StartWorker(JsonObject p,JsonObject req){starts++;return req;}
    // METHODS
    public async Task<int> Run() {
        int count=0;
        foreach(string scenario in new[]{"good","squad","ordinary","stop","replace","expire","old","map","mode",
                "commander","round","scene","source","token","device","not-ready","replay","unverified","altered","cancel"}) {
            change=scenario;
            probes=starts=0;
            var shown=new JsonObject{["device"]="adb",["token"]=JointToken,["mode"]="joint",["modeId"]="mode_multi_funny",
                ["stageId"]="act3autochess_m01",["round"]=2,["commander"]="band_jesica",["ok"]=true,["ready"]=true,
                ["scene"]="preparation",["source"]="adb"};
            var context=new JsonObject();
            foreach(var name in new[]{"modeId","stageId","commander","round"})context[name]=shown[name]!.DeepClone();
            var p=new JsonObject{["device"]="adb",["token"]=JointToken,["mode"]="joint",["style"]="leithanien",
                ["captureContext"]=context,["captureAfterSupply"]=scenario!="ordinary",["squad10"]=scenario=="squad",
                ["confirm"]=scenario!="cancel"};
            var selected=scenario=="squad"?AlphaModel.Previous:AlphaModel.Default;
            if(scenario!="ordinary"){
                p["alphaModel"]=selected;
                p["alphaModelSha256"]=AlphaModel.Hash(selected);
            }
            var style=new JsonObject{["id"]="leithanien",["status"]="rules"};
            seen=Environment.TickCount64;
            verified=shown.DeepClone().AsObject();
            current=shown.DeepClone().AsObject();
            current.Remove("device");current.Remove("token");
            if(!CanOfferCapture(shown))throw new Exception("valid preparation not offered");
            switch(scenario) {
                case "map":current["stageId"]="other";break;
                case "mode":current["modeId"]="other";break;
                case "commander":current["commander"]="band_bonus";break;
                case "round":current["round"]=3;break;
                case "scene":current["scene"]="battle";break;
                case "source":current["source"]="image";break;
                case "token":current["token"]="127.0.0.1:16416";break;
                case "device":current["device"]="pc";break;
                case "not-ready":current["ready"]=false;break;
                case "replay":current["replay"]=true;break;
                case "unverified":current["unverified"]=true;break;
                case "old":seen-=90001;break;
                case "altered":context["round"]=3;break;
            }
            bool success=scenario is "good" or "squad" or "ordinary";
            bool read=scenario is not ("old" or "ordinary" or "cancel" or "altered");
            JsonObject? output=null;
            try{output=await Launch(p,style);}
            catch(InvalidOperationException) when(!success){}
            if((output!=null)!=success||starts!=(success?1:0)||probes!=(read?1:0)
                ||scenario!="ordinary"&&verified!=null)throw new Exception("unexpected transition "+scenario);
            if(output!=null&&(!AlphaModel.Matches(output,selected)||output.ContainsKey("captureAfterSupply")||output.ContainsKey("captureContext")||
                output["round"]!.GetValue<int>()!=2||output.ContainsKey("squad10")!=(scenario=="squad")))
                throw new Exception("unexpected request "+scenario);
            count++;
        }
        foreach(var scenario in new[]{"valid","edge","late","backwards","round","unreadable","warning","invalid"}) {
            long started=1L<<34, age=scenario switch {"edge"=>5000, "late"=>5001, "backwards"=>-1, _=>4999};
            var match=new JsonObject{["mode"]="joint",["device"]="pc",["round"]=2,["clockSeconds"]=10};
            var req=new JsonObject{["mode"]="joint",["device"]="pc",["round"]=scenario=="round"?3:2};
            if(scenario=="unreadable")match.Remove("clockSeconds");
            if(scenario=="warning")match["clockWarning"]="unreadable";
            if(scenario=="invalid")match["clockSeconds"]=10.0;
            try {
                BindPcTime(req,match,started,started+age);
                if(scenario!="valid"||req["pcProbeTick"]!.GetValue<long>()!=started||
                   req["pcProbeSeconds"]!.GetValue<int>()!=10)throw new Exception("unexpected clock "+scenario);
            }catch(InvalidOperationException) when(scenario!="valid"){
                if(req.ContainsKey("pcProbeTick")||req.ContainsKey("pcProbeSeconds"))
                    throw new Exception("partial clock "+scenario);
            }
            count++;
        }
        return count;
    }
}
'@
$trees=[List[SyntaxTree]]::new()
foreach ($file in 'SupplyHandoff.cs','StopIdentity.cs','AlphaModel.cs'){
    $trees.Add([CSharpSyntaxTree]::ParseText([IO.File]::ReadAllText("$src/$file")))
}
$trees.Add([CSharpSyntaxTree]::ParseText($fixture.Replace('// METHODS',($methods -join [Environment]::NewLine))))
$refs=[List[MetadataReference]]::new()
$runtime=[IO.Path]::GetDirectoryName([object].Assembly.Location)
foreach ($file in [IO.Directory]::EnumerateFiles($runtime,'*.dll')) {
    if([IO.Path]::GetFileName($file) -match '^System\.(Private\.CoreLib|Runtime.*|Collections.*|Text.*|Memory|Security\.Cryptography|ComponentModel.*|Linq|Threading.*)\.dll$'){
        $refs.Add([MetadataReference]::CreateFromFile($file))
    }
}
$options=[CSharpCompilationOptions]::new([OutputKind]::DynamicallyLinkedLibrary)
$compiler=[CSharpCompilation]::Create('OfflineLaunch'+[guid]::NewGuid().ToString('N'),$trees,$refs,$options)
$buffer=[IO.MemoryStream]::new()
try {
    $result=$compiler.Emit($buffer)
    if(!$result.Success){throw ($result.Diagnostics -join [Environment]::NewLine)}
    $type=[Reflection.Assembly]::Load($buffer.ToArray()).GetType('ArkAuto.OfflineLaunch')
    $fixtureType=[Activator]::CreateInstance($type)
    $count=$fixtureType.Run().GetAwaiter().GetResult()
    if ($count -ne 28) {throw 'Missing launch cases'}
    [ordered]@{offline=$true;checks=$count;deviceInputs=0;syntheticProbe=$true;workerProcesses=0} | ConvertTo-Json
} finally {$buffer.Dispose()}
