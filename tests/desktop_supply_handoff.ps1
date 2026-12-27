#requires -Version 7.5
using namespace Microsoft.CodeAnalysis
using namespace Microsoft.CodeAnalysis.CSharp
using namespace System.Collections.Generic
param([string] $Scratch = [IO.Path]::GetTempPath())
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if (-not $IsWindows) { throw 'Windows file identity support is required.' }

# Compile the two unmodified production files in separate syntax trees. No
# controller, desktop window, Python backend or real session is instantiated.
$fixture = @'
using System;
using System.IO;
using System.Text.Json.Nodes;
namespace ArkAuto;

public static class HandoffTests
{
    const string Session="20261227-152600-12abef";
    const int Pid=4137;
    const string Prompt="道具补给未核实本人回合，未点击，请手动接手选择并确认到账";
    static string Peer(int occupied,int seconds)=>
        $"道具补给由队友决策中，已占 {occupied} 格，余 {seconds} 秒。尚未验证本人确认页，请接手";
    static long Now()=>DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
    static JsonObject Parsed(JsonObject obj)=>JsonObject.Parse(obj.ToJsonString())!.AsObject();
    static JsonObject Request()=>Parsed(new JsonObject{
        ["session"]=Session,["clientVersion"]="0.7.0",["buildId"]="build-a",["mode"]="joint",
        ["start"]="jointBriefing",["device"]="adb",["token"]="127.0.0.1:16384"});
    static JsonObject Status(long time)=>Parsed(new JsonObject{
        ["session"]=Session,["clientVersion"]="0.7.0",["buildId"]="build-a",["mode"]="joint",
        ["start"]="jointBriefing",["device"]="adb",["pid"]=Pid,["active"]=false,
        ["state"]="error",["modeId"]="mode_multi_funny",["waitingBriefing"]=false,
        ["commander"]="band_siracusa",["supplyPicks"]=0,["supplyHandoffs"]=0,
        ["message"]=Prompt,["equipmentStopMs"]=time});
    static SupplyHandoff Ticket(string? marker=null)=>
        SupplyHandoff.Arm(true,Request(),Pid,marker)??throw new Exception("Eligible request rejected");

    public static int Run(string root)
    {
        int checks=0;
        void Check(bool ok,string name){
            if(!ok)throw new Exception("Failed: "+name);
            checks++;
        }
        void Deny(SupplyHandoff ticket,string name){
            try {ticket.Verify(root);}
            catch(IOException){checks++;return;}
            throw new Exception("Unexpected permit: "+name);
        }
        var request=Request();
        request["consent"]=true;request["autoSample"]=true;
        Check(SupplyHandoff.Arm(false,Parsed(request),Pid,null)==null,"JSON cannot grant consent");
        Check(SupplyHandoff.Arm(true,Request(),0,null)==null,"no worker");
        Check(SupplyHandoff.Arm(true,Request(),-1,null)==null,"invalid PID");
        Check(SupplyHandoff.Arm(true,Request(),Pid,"")==null,"unreadable identity");
        Check(Ticket().Session==Session,"bound session");
        foreach(var field in Request()){
            var bad=Request();bad.Remove(field.Key);
            Check(SupplyHandoff.Arm(true,Parsed(bad),Pid,null)==null,"missing request "+field.Key);
            bad[field.Key]=false;
            Check(SupplyHandoff.Arm(true,Parsed(bad),Pid,null)==null,"wrong request type "+field.Key);
        }
        foreach(var (key,value) in new[]{
            ("session","../"+Session),("session",Session+"\n"),("session",Session.ToUpperInvariant()),
            ("session",Session[..^1]),("device","pc"),("mode","solo"),("start","resume"),
            ("start","joint"),("token","127.0.0.1:16385"),("token","localhost:16384"),
            ("clientVersion"," "),("buildId","") }){
            var bad=Request();bad[key]=value;
            Check(SupplyHandoff.Arm(true,Parsed(bad),Pid,null)==null,"wrong request "+key+" "+value);
        }

        const long at=1800000000000L;
        var ok=Ticket();
        Check(ok.Take(Status(at),at),"valid stop");
        Check(!ok.Take(Status(at),at+1),"one use only");
        Check(Ticket().Take(Status(at),at+8000),"inclusive expiry");
        Check(!Ticket().Take(Status(at),at+8001),"late by one millisecond");
        Check(!Ticket().Take(Status(at),at-1),"future");
        Check(!Ticket().Take(Status(0),0),"missing time origin");
        Check(!Ticket().Take(Status(long.MinValue),long.MaxValue),"overflow");
        Check(!Ticket().Take(Status(long.MaxValue),at),"future maximum");
        var expired=Ticket();
        Check(!expired.Take(Status(at),at+8001)&&!expired.Take(Status(at+8001),at+8001),
              "later poll cannot revive an expired record");
        foreach(var field in Status(at)){
            var bad=Status(at);bad.Remove(field.Key);
            Check(!Ticket().Take(Parsed(bad),at),"missing status "+field.Key);
            bad[field.Key]=null;
            Check(!Ticket().Take(Parsed(bad),at),"null status "+field.Key);
        }
        void InvalidField(string key,JsonNode? value){
            var bad=Status(at);bad[key]=value;
            var ticket=Ticket();
            Check(!ticket.Take(Parsed(bad),at),"wrong status "+key+" "+value);
            Check(!ticket.Take(Status(at),at),"replay after rejection "+key);
        }
        InvalidField("pid",Pid+1);InvalidField("pid",Pid.ToString());
        InvalidField("active",true);InvalidField("active",0);
        InvalidField("waitingBriefing",true);InvalidField("waitingBriefing","false");
        InvalidField("clientVersion","0.6.9");InvalidField("buildId","build-b");
        InvalidField("session","20261227-152600-12abed");InvalidField("state","done");
        InvalidField("state","stopped");InvalidField("start","resume");
        InvalidField("mode","solo");InvalidField("device","pc");
        InvalidField("modeId","mode_multi_abyss");InvalidField("commander","  ");
        InvalidField("equipmentStopMs",at.ToString());InvalidField("equipmentStopMs",false);
        InvalidField("equipmentStopMs",JsonObject.Parse("1800000000000.5"));
        foreach(var key in new[]{"supplyPicks","supplyHandoffs"}){
            InvalidField(key,1);InvalidField(key,false);InvalidField(key,"0");
        }
        foreach(var key in new[]{"unverified","stopReason","outcome","recoveredAt"}){
            InvalidField(key,null);InvalidField(key,false);InvalidField(key,"old");
        }
        foreach(var text in new[]{Peer(0,30),Peer(2,10),Peer(3,1)}){
            var row=Status(at);row["message"]=text;
            Check(Ticket().Take(Parsed(row),at),"peer message "+text);
        }
        foreach(var text in new[]{"Timed out waiting for the next screen after equipmentSelection",
                   "No equipment offer could be identified","机密商店无法核实本人选择，请接手",
                   "未核实本人回合和六张装备，未点击","道具补给","道具补给，请手动接管","上次记录 "+Prompt,Prompt+"\n",
                   Prompt+"。",Peer(2,15)+"\n",Peer(4,15),Peer(6,15),Peer(7,15),
                   Peer(1,31),Peer(1,0),Peer(1,-1),
                   Peer(1,8).Replace("8 秒","08 秒"),"补给装备选择完成","正在整备"})
            InvalidField("message",text);

        var runtime=Path.Combine(root,".runtime");
        var runs=Path.Combine(root,"runs");
        var desktop=Path.Combine(runs,"desktop");
        var run=Path.Combine(desktop,Session);
        var marker=Path.Combine(runtime,"STOP-MUMU");
        var stop=Path.Combine(run,"STOP");
        var prior=Path.Combine(run,"prior-stop");
        var superseded=Path.Combine(run,"prior-stop.superseded");
        var archive=Path.Combine(root,"fixture-archive");
        SupplyHandoff Accepted(string? identity=null){
            var ticket=Ticket(identity);
            var now=Now();
            Check(ticket.Take(Status(now),now),"fresh fixture receipt");
            return ticket;
        }
        try{
            Directory.CreateDirectory(runtime);
            Deny(Accepted(),"missing task folder");
            Directory.CreateDirectory(run);
            Deny(Ticket(),"verify before worker exit");
            JsonObject Locks(string? version)=>new JsonObject{
                ["adb"]=version!=null,["adbVersion"]=version,["pc"]=true,["pcVersion"]="pc-stop"};
            void Revoked(JsonObject snapshot,bool active,string? approved,string name){
                var ticket=Ticket(approved);
                ticket.ObserveStops(snapshot,active,run);
                ticket.ObserveStops(Locks(approved),false,run);
                Check(!ticket.Take(Status(at),at),name);
            }
            Revoked(Locks("other"),true,null,"transient external stop");
            Revoked(Locks("other"),true,"old","stop while original parked");
            Revoked(Locks("old"),true,"old","even the original must stay parked while active");
            Revoked(Locks("other"),false,null,"stop at first exit snapshot");
            Revoked(Locks("other"),false,"old","replacement at first exit snapshot");
            Revoked(Locks(null),false,"old","missing restored identity");
            Revoked(Locks(""),true,null,"unreadable external stop");
            Revoked(new JsonObject{["adb"]=false},true,null,"missing identity field");
            Revoked(new JsonObject{["adb"]=false,["adbVersion"]="other"},true,null,"inconsistent snapshot");
            var local=Ticket();
            File.WriteAllText(stop,"stop");
            local.ObserveStops(Locks(null),true,run);
            File.Delete(stop);
            local.ObserveStops(Locks(null),false,run);
            Check(!local.Take(Status(at),at),"session stop disappeared before exit");
            var next=Ticket();
            next.ObserveStops(Locks(null),true,run);
            next.ObserveStops(Locks(null),false,run);
            Check(next.Take(Status(at),at),"fresh consent independent of past stops and PC");
            // At the poll, the stop was one millisecond in the future. The
            // real verification clock has since passed it, without a sleep.
            var future=Ticket();
            long timestamp=Now()-100;
            Check(!future.Take(Status(timestamp),timestamp-1),"future stop refused");
            Deny(future,"future stop cannot revive when the clock catches up");
            Check(!future.Take(Status(timestamp),timestamp+1),"future stop consumes its request");
            var late=Ticket();
            long old=Now()-60000;
            Check(late.Take(Status(old),old),"valid at original stop");
            Deny(late,"handshake completed too late");
            var absent=Accepted();
            absent.Verify(root);absent.Verify(root);checks+=2;
            foreach(var path in new[]{stop,prior,superseded,marker}){
                File.WriteAllText(path,"changed");
                Deny(absent,"appeared while waiting "+Path.GetFileName(path));
                Check(File.ReadAllText(path)=="changed","rejection preserves "+Path.GetFileName(path));
                File.Delete(path);
            }
            var stamp=DateTime.UtcNow.AddMinutes(-2);
            void Write(string text){
                File.WriteAllText(marker,text);
                File.SetCreationTimeUtc(marker,stamp);
                File.SetLastWriteTimeUtc(marker,stamp);
            }
            Write("one");
            var identity=StopIdentity.Read(marker)!;
            var restored=Accepted(identity);
            var approved=Ticket(identity);
            File.Move(marker,prior);
            approved.ObserveStops(Locks(null),true,run);
            Deny(restored,"earlier stop still parked");
            File.Move(prior,marker);
            approved.ObserveStops(Locks(StopIdentity.Read(marker)),false,run);
            approved.ObserveStops(Locks(StopIdentity.Read(marker)),false,run);
            var now=Now();
            Check(approved.Take(Status(now),now),"matching restored identity survives repeated exit snapshots");
            approved.Verify(root);checks++;
            restored.Verify(root);checks++;
            Check(StopIdentity.Read(marker)==identity,"original marker returned");
            var changed=Accepted(identity);
            changed.Verify(root);checks++;
            Write("two");
            Check(File.GetCreationTimeUtc(marker)==stamp&&File.GetLastWriteTimeUtc(marker)==stamp,
                  "equal-length rewrite has matching timestamps");
            Deny(changed,"same-length rewrite between launch and permit");
            Check(File.ReadAllText(marker)=="two","rewritten marker retained");
            var replaced=Accepted(StopIdentity.Read(marker));
            File.Move(marker,archive);
            Deny(replaced,"marker missing");
            Write("two");
            Deny(replaced,"replacement with same bytes and times");
            var locked=Accepted(StopIdentity.Read(marker));
            using(var writer=File.Open(marker,FileMode.Open,FileAccess.Write,FileShare.ReadWrite)){
                Deny(locked,"concurrent writer");
            }
            Check(File.ReadAllText(archive)=="two"&&File.ReadAllText(marker)=="two","fixtures preserved");
        }finally{
            foreach(var path in new[]{marker,stop,prior,superseded,archive})File.Delete(path);
            foreach(var path in new[]{run,desktop,runs,runtime})if(Directory.Exists(path))Directory.Delete(path);
        }
        return checks;
    }
}
'@
$trees=[List[SyntaxTree]]::new()
foreach ($file in 'SupplyHandoff.cs','StopIdentity.cs') {
    $source=[IO.File]::ReadAllText((Join-Path $PSScriptRoot "../client/shell/$file"))
    $trees.Add([CSharpSyntaxTree]::ParseText($source))
}
$trees.Add([CSharpSyntaxTree]::ParseText($fixture))
$refs=[List[MetadataReference]]::new()
$runtime=[IO.Path]::GetDirectoryName([object].Assembly.Location)
foreach ($lib in 'System.Private.CoreLib','System.Runtime','System.Collections','System.Text.Json',
        'System.Text.RegularExpressions','System.Memory','System.Runtime.InteropServices',
        'System.Security.Cryptography','Microsoft.Win32.Primitives','System.ComponentModel.Primitives') {
    $refs.Add([MetadataReference]::CreateFromFile((Join-Path $runtime "$lib.dll")))
}
$opts=[CSharpCompilationOptions]::new([OutputKind]::DynamicallyLinkedLibrary).WithConcurrentBuild($false).WithNullableContextOptions([NullableContextOptions]::Enable)
$test=[CSharpCompilation]::Create('Handoff'+[guid]::NewGuid().ToString('N'),$trees,$refs,$opts)
$buffer=[IO.MemoryStream]::new()
$parent=[IO.Directory]::CreateDirectory([IO.Path]::GetFullPath($Scratch))
$root=[IO.Directory]::CreateDirectory([IO.Path]::Combine($parent.FullName,'handoff-'+[guid]::NewGuid().ToString('N')))
try {
    $emitted=$test.Emit($buffer)
    if (!$emitted.Success) {
        throw (($emitted.Diagnostics | Where-Object Severity -eq Error | Select-Object -First 15) -join [Environment]::NewLine)
    }
    $type=[Reflection.Assembly]::Load($buffer.ToArray()).GetType('ArkAuto.HandoffTests')
    $checks=$type.GetMethod('Run').Invoke($null,[object[]]@($root.FullName))
} finally {
    $buffer.Dispose()
    [IO.Directory]::Delete($root.FullName)
}
[ordered]@{ Checks=$checks; Passed=$true } | ConvertTo-Json -Compress
