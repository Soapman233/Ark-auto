#requires -Version 7.4
using namespace Microsoft.CodeAnalysis
using namespace Microsoft.CodeAnalysis.CSharp
using namespace Microsoft.CodeAnalysis.CSharp.Syntax
using namespace System.Collections.Generic

# No WPF activation, OS process, event handle or filesystem marker. Only C# source is read.
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$sourceDir=Join-Path $PSScriptRoot '../client/shell'
$hashes=[ordered]@{}
$trees=@{}
foreach($file in 'Controller.cs','Recovery.cs','Shell.xaml.cs','RecoveryNotice.cs','JointBriefing.cs'){
    $source=[IO.File]::ReadAllText((Join-Path $sourceDir $file))
    $hashes[$file]=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($source)))
    $trees[$file]=[CSharpSyntaxTree]::ParseText($source).GetRoot()
}
function Get-DeliveryMembers([string]$File,[string]$Class,[string[]]$Names){
    $decl=@($trees[$File].DescendantNodes() | Where-Object { $_ -is [ClassDeclarationSyntax] -and $_.Identifier.ValueText -ceq $Class })
    if($decl.Count -ne 1){throw "Expected one declaration for $Class in $File"}
    foreach($name in $Names){
        $selected=@($decl[0].Members | Where-Object {
            $name -eq '*' -or ($_ -is [MethodDeclarationSyntax] -and $_.Identifier.ValueText -ceq $name)
        })
        if(!$selected.Count -or ($name -ne '*' -and $selected.Count -ne 1)){throw "Missing or ambiguous $Class.$name"}
        $selected
    }
}
$control=Get-DeliveryMembers 'Controller.cs' Controller Read,Restore,Stop,Status,History,RecordExit,CheckExit
$recovery=Get-DeliveryMembers 'Recovery.cs' Recovery CheckSession,CheckHistory,Marker,Sessions,Restore,Interrupt,Reconcile
$view=Get-DeliveryMembers 'Shell.xaml.cs' Shell Val,Words,Id,Buttons,WindowClosing,UpdateStatus,ReverseMetrics,SessionMetrics
$view+=Get-DeliveryMembers 'JointBriefing.cs' Shell HoldBriefing
$notice=Get-DeliveryMembers 'RecoveryNotice.cs' Shell '*'
# Execute only the guard clauses and the running branch. A new launch must never be reachable.
$click=Get-DeliveryMembers 'Shell.xaml.cs' Shell StartClick
$prefix=[List[string]]::new()
foreach($statement in $click.Body.Statements){
    $prefix.Add($statement.ToString())
    if($statement -is [IfStatementSyntax] -and $statement.Condition.ToString() -ceq 'running'){break}
}
if($prefix[-1] -notmatch 'Call\("stop"\)' -or $trees['Shell.xaml.cs'].ToString() -notmatch 'Closing\s*\+=\s*WindowClosing'){
    throw 'Check the live stop and window close handlers'
}
$fixture=@'
#nullable enable
using System;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using File=MemoryFiles;
using Directory=MemoryFiles;
using static Scenario;

static class Program {
    public const string Version="v0.13.6";
    public static string BuildId(string path)=>"test-build";
}
static class Scenario {
    public const string Root="memory-only",Session="20000101-000000-abc123";
    public const string RunId="abc1230123456789abcdef0123456789";
    public static string Runs=>Path.Combine(Root,"runs/desktop");
    public static string Folder=>Path.Combine(Runs,Session);
    public static string StatusPath=>Path.Combine(Folder,"status.json");
    public static string Prior=>Path.Combine(Folder,"prior-stop");
    public static string Marker=>Recovery.Marker(Root,"pc");
    public static string RequestPath=>Path.Combine(Folder,"request.json");
    public static string ExitPath=>Path.Combine(Folder,"worker-exit.json");
    public static readonly List<string> Checks=new();
    public static void Check(string name,bool ok){
        if(!ok)throw new InvalidOperationException("STOP delivery regression: "+name);
        Checks.Add(name);
    }
    public static bool Yes(JsonObject row,string key)=>row[key]?.GetValue<bool>()==true;
    public static string State(JsonObject row)=>row["state"]?.ToString()??"";
    public static JsonObject Receipt(string state)=>new(){
        ["session"]=Session,["runId"]=RunId,["device"]="pc",["mode"]="joint",["clientVersion"]=Program.Version,
        ["buildId"]=Program.BuildId(Root),["round"]=3,["actions"]=4,["pid"]=19,["state"]=state,
        ["updatedAt"]="2000-01-01T00:00:00+00:00",
        ["message"]=state switch{"stopped"=>"已收到停止请求","done"=>"本局已完成","error"=>"模拟异常",_=>"正在整备"}
    };
}
static class MemoryFiles {
    public static readonly Dictionary<string,string> Data=new();
    public static int Attempts,RecoveryFailures;
    public static bool FileOk,Denied,ExitWriteDenied;
    public static void Reset(string? state="running",bool prior=false) {
        Data.Clear(); Attempts=RecoveryFailures=0; FileOk=Denied=ExitWriteDenied=false;
        var request=Receipt("starting");
        request["workerExitRequired"]=true;
        request["ownerPid"]=17;
        Data[RequestPath]=request.ToJsonString();
        if(state!=null)Data[StatusPath]=Receipt(state).ToJsonString();
        if(prior)Data[Prior]="prior";
    }
    public static bool Exists(string p)=>p==Runs||Data.ContainsKey(p);
    public static string ReadAllText(string p)=>Data[p];
    public static void WriteAllText(string p,string value){
        if(p==Path.Combine(Folder,"STOP")){
            Attempts++;
            if(!FileOk){
                if(Denied)throw new UnauthorizedAccessException("virtual denial");
                throw new IOException("virtual write failure");
            }
        } else if(p==StatusPath+".recover"){
            if(RecoveryFailures>0){RecoveryFailures--;throw new IOException("virtual recovery failure");}
        } else throw new InvalidOperationException("Unexpected virtual write");
        Data[p]=value;
    }
    public static void Move(string from,string to){
        if(Data.ContainsKey(to))throw new IOException("virtual name conflict");
        Data.Add(to,Data[from]);Data.Remove(from);
    }
    public static void Replace(string from,string to,string backup){
        Data[backup]=Data[to];Data.Remove(to);Move(from,to);
    }
    public static IEnumerable<string> EnumerateDirectories(string p,string mask,EnumerationOptions options)=>
        Data.Keys.Where(path=>Path.GetFileName(path)=="request.json").Select(path=>path[..^("/request.json".Length)]).ToArray();
    sealed class ExitTemp:MemoryStream {
        protected override void Dispose(bool disposing){
            if(disposing)Data[ExitPath+".tmp"]=Encoding.UTF8.GetString(ToArray());
            base.Dispose(disposing);
        }
    }
    public static Stream Open(string path,FileMode mode,FileAccess access,FileShare share){
        if(path!=ExitPath+".tmp"||mode!=FileMode.CreateNew||access!=FileAccess.Write||share!=FileShare.None)
            throw new InvalidOperationException("Unexpected virtual open");
        if(ExitWriteDenied||!Data.TryAdd(path,""))throw new IOException("virtual exit create failure");
        return new ExitTemp();
    }
    public static DateTime GetLastWriteTimeUtc(string p)=>DateTime.UnixEpoch;
}
static class Recovery {
    static bool Alive(int pid,DateTime stamp)=>throw new InvalidOperationException("No process inspection");
    //RECOVERY
}
static class AlphaModel {
    public static bool Matches(JsonNode s,string id)=>throw new InvalidOperationException();
    public static bool MatchesReport(JsonNode s,string id)=>throw new InvalidOperationException();
    public static string Summary(JsonNode s)=>"";
}
class FakeWorker {
    public int Id=>19;
    public bool HasExited;
    public int ExitCode;
    public bool Disposed;
    public void Dispose(){if(Disposed)throw new InvalidOperationException();Disposed=true;}
}
class Controller {
    public FakeWorker? worker=new();
    public string? activeRunId=RunId;
    string? session=Session,lockFile=Marker,requestedAlpha;
    string runs=Runs;
    string RunDir=>Folder;
    object? verified,pendingCapture=new();
    bool stopping,stopWriteUnconfirmed,exitWriteFailed,briefing,launching;
    public bool ChannelOk;
    public int Signals,Closes;
    public bool HasCapture=>pendingCapture!=null;
    bool SignalStopChannel(){Signals++;return ChannelOk;}
    void CloseStopChannel(){Closes++;}
    void StopSampling(){} void StopReview(){}
    JsonObject Locks()=>new();
    public JsonObject Poll()=>Status();
    public JsonArray Records()=>History();
    public JsonObject Record()=>Records().Single()!.AsObject();
    public void Exit(int code=0){worker!.ExitCode=code;worker.HasExited=true;}
    //CONTROLLER
}
enum Visibility { Visible,Collapsed }
enum WindowState { Normal,Minimized }
enum TaskbarItemProgressState { Paused,Error }
class TaskbarItemInfo {public string Description="";public int ProgressValue;public TaskbarItemProgressState ProgressState;}
class Widget {
    public string Text="";
    public bool IsEnabled;
    public object? Background,ToolTip,Content;
    public Visibility Visibility;
}
class Timer {
    public bool Enabled=true;
    public void Stop()=>Enabled=false;
    public void Start()=>Enabled=true;
}
public class Shell {
    Controller control=new();
    bool running=true,stopping,busy,closing,preview,handoffSampling,endingSample,lessonActive,awaitingJoint,briefingStopSeen;
    bool Replay,Guided,CanWaitJoint,Equipped=true,CanLesson,captureAfterSupply=true,preferReward;
    string? jointPlan;
    const string packageRoot=Root, Device="pc", port="16384";
    string lamp="",lastReport="";
    int settlements;
    readonly Timer poll=new();
    readonly JsonObject info=new(),db=new(),Current=new();
    readonly JsonArray styles=new();
    readonly List<string> logs=new();
    readonly Dictionary<string,Widget> navigation=new();
    readonly Widget Options=new(), MatchOptions=new(), Launch=new(), Observe=new(), Devices=new(), After=new();
    readonly Widget WaitJoint=new(),JointHint=new(),Start=new(),ThemeButton=new(),StartText=new(),StartIcon=new();
    readonly Widget ResumeLive=new(),Brief=new(),Desc=new(),CoreLine=new();
    TaskbarItemInfo? TaskbarItemInfo;
    WindowState WindowState;
    string BrushOf(string value)=>value;
    void Log(string text,string tone="")=>logs.Add(text);
    void LampState(string text,bool on=false)=>lamp=text;
    void StopHandoffSample()=>throw new InvalidOperationException();
    bool RenderJoint(JsonObject s)=>throw new InvalidOperationException("Unexpected warmup");
    void RenderLessonStatus(JsonObject s,bool active)=>throw new InvalidOperationException("Unexpected lesson");
    void RefreshPlan(){}
    void AfterSettlement()=>settlements++;
    Task TryHandoffSample(JsonObject s)=>throw new InvalidOperationException("Unexpected sample");
    Task<JsonNode?> Call(string action){
        if(action=="stop")control.Stop();
        return Task.FromResult<JsonNode?>(action switch {
            "status" or "stop"=>control.Poll(),"history"=>control.Records(),
            _=>throw new InvalidOperationException("Unexpected call "+action)
        });
    }
    //SHELL
    //NOTICE
    async Task Press(){
        //STOPBRANCH
    }
    static Shell StartFixture(){
        var ui=new Shell{runSession=Session,runMode="joint",runDevice=Device};
        ui.Buttons();
        return ui;
    }
    static bool TryStop(Controller c){
        try { c.Stop();return true; }
        catch(Exception e) when(e is IOException or UnauthorizedAccessException) {return false;}
    }
    static JsonObject Restart(){
        if(!Recovery.Reconcile(Root,(_,_)=>false))throw new InvalidOperationException("Reconcile");
        return new Controller{worker=null,activeRunId=null}.Record();
    }
    static void Transports(bool channel,bool file){
        string name=$"channel={channel}/file={file}/";
        MemoryFiles.Reset(prior:true);
        var c=new Controller{ChannelOk=channel};
        MemoryFiles.FileOk=file;
        bool sent=channel||file;
        Check(name+"outcome",TryStop(c)==sent);
        Check(name+"independent-attempts",MemoryFiles.Attempts==1&&c.Signals==1&&!c.HasCapture);
        Check(name+"prior-restored",MemoryFiles.Data[Marker]=="prior"&&!MemoryFiles.Exists(Prior));
        for(int i=1;i<=2;i++){
            var s=c.Poll();
            Check(name+"poll-"+i,Yes(s,"active")&&State(s)=="running"&&Yes(s,"stopSent")==sent&&
                Yes(s,"stopWriteUnconfirmed")!=sent&&s["message"]!.ToString().Contains(sent?"等待":"重试停止"));
        }
        Check(name+"no-poll-send",MemoryFiles.Attempts==1&&c.Signals==1&&c.Closes==0);
        Check(name+"receipt-unchanged",JsonNode.DeepEquals(JsonNode.Parse(MemoryFiles.Data[StatusPath]),Receipt("running")));
        // Keep a successful send across a subsequent close attempt, without claiming receipt.
        c.ChannelOk=MemoryFiles.FileOk=false;
        Check(name+"second-failure",TryStop(c)==sent&&Yes(c.Poll(),"stopSent")==sent);
        c.Exit();
        var ended=c.Poll();
        Check(name+"exit-no-receipt",State(ended)=="interrupted"&&!Yes(ended,"active")&&
            !ended.ContainsKey("stopSent")&&!ended.ContainsKey("stopWriteUnconfirmed")&&ended["recoveredAt"]!=null);
        Check(name+"retain-last-observation",ended["round"]!.GetValue<int>()==3&&ended["actions"]!.GetValue<int>()==4&&
            MemoryFiles.Exists(Path.Combine(Folder,"last-observation.json")));
        Check(name+"idempotent",State(c.Poll())=="interrupted"&&c.Closes==1&&State(c.Record())=="interrupted"&&
            State(Restart())=="interrupted");
    }
    static void Retry(string mode){
        MemoryFiles.Reset();
        MemoryFiles.Denied=mode=="lesson";
        var ui=StartFixture();
        if(mode=="warmup"){ui.jointPlan="waiting";ui.awaitingJoint=true;}
        if(mode=="lesson")ui.lessonActive=true;
        ui.Press().GetAwaiter().GetResult();
        void CanRetry(string phase){
            Check(mode+"/"+phase,ui.running&&!ui.stopping&&ui.stopRequested&&!ui.captureAfterSupply&&
                ui.Start.IsEnabled&&ui.StartText.Text=="重试停止"&&ui.lamp=="待核对"&&ui.Brief.Text=="待核对"&&
                ui.Desc.Text.Contains("重试停止")&&!ui.Desc.Text.Contains("已发送")&&ui.poll.Enabled);
        }
        CanRetry("failed");
        ui.UpdateStatus().GetAwaiter().GetResult();
        CanRetry("poll-1");
        MemoryFiles.Data[StatusPath]=Receipt("starting").ToJsonString();
        ui.UpdateStatus().GetAwaiter().GetResult();
        CanRetry("poll-2");
        Check(mode+"/no-retry-until-click",MemoryFiles.Attempts==1);
        if(mode=="warmup")ui.control.ChannelOk=true;
        else MemoryFiles.FileOk=true;
        ui.Press().GetAwaiter().GetResult();
        ui.UpdateStatus().GetAwaiter().GetResult();
        Check(mode+"/manual-retry",ui.running&&ui.stopRequested&&ui.stopping&&!ui.Start.IsEnabled&&
              ui.Desc.Text.Contains("等待")&&ui.lamp=="正在停止"&&MemoryFiles.Attempts==2&&ui.control.Signals==2);
        ui.Press().GetAwaiter().GetResult();
        Check(mode+"/no-duplicate",MemoryFiles.Attempts==2);
    }
    static void Terminal(string final,bool stop,bool delivered,string label,bool stopReceipt=false){
        MemoryFiles.Reset();
        var ui=StartFixture();
        ui.control.ChannelOk=delivered;
        if(stop)ui.Press().GetAwaiter().GetResult();
        string name=$"{final}/stop={stop}/sent={delivered}/receipt={stopReceipt}";
        var receipt=Receipt(final);
        if(final=="done")receipt["outcome"]="completed";
        if(stopReceipt)receipt["stopReason"]="已收到停止请求";
        MemoryFiles.Data[StatusPath]=receipt.ToJsonString();
        if(stop){
            ui.UpdateStatus().GetAwaiter().GetResult();
            Check(name+"/wait-for-exit",ui.running&&ui.settlements==0&&ui.lamp==(delivered?"正在停止":"待核对"));
        }
        ui.control.Exit(final=="error"?2:0);
        ui.UpdateStatus().GetAwaiter().GetResult();
        ui.UpdateStatus().GetAwaiter().GetResult();
        bool settle=!stop&&final=="done";
        Check(name+"/ui",!ui.running&&!ui.poll.Enabled&&ui.lamp==label&&ui.settlements==(settle?1:0));
        string expected=final=="running"?"interrupted":final;
        var record=ui.control.Record();
        Check(name+"/history",State(record)==expected&&State(Restart())==expected);
        if(expected==final)Check(name+"/preserved",JsonNode.DeepEquals(receipt,JsonNode.Parse(MemoryFiles.Data[StatusPath])));
        if(final=="error")Check(name+"/error-visible",ui.logs.Any(t=>t.Contains("模拟异常")));
        if(stop&&final=="done")Check(name+"/stop-receipt",ui.Desc.Text.Contains("未收到停止回执")!=stopReceipt);
    }
    static void WindowClose(){
        MemoryFiles.Reset();
        var ui=StartFixture();
        var e=new System.ComponentModel.CancelEventArgs(true);
        ui.WindowClosing(ui,e);
        Check("close/already-cancelled",MemoryFiles.Attempts==0&&!ui.closing&&ui.poll.Enabled);
        e=new();
        ui.WindowClosing(ui,e);
        Check("close/failure-preserves-window",e.Cancel&&!ui.closing&&ui.running&&ui.poll.Enabled&&
            ui.Start.IsEnabled&&ui.StartText.Text=="重试停止"&&!ui.captureAfterSupply);
        ui.UpdateStatus().GetAwaiter().GetResult();
        Check("close/poll-preserves-failure",ui.lamp=="待核对"&&ui.Desc.Text.Contains("重试停止"));
        ui.control.ChannelOk=true;
        e=new();
        ui.WindowClosing(ui,e);
        Check("close/retry",!e.Cancel&&ui.closing&&!ui.poll.Enabled&&MemoryFiles.Attempts==2);
        Check("close/restart",State(Restart())=="interrupted");
    }
    static void RecoveryCases(){
        foreach(bool recovered in new[]{false,true}){
            MemoryFiles.Reset();
            var old=Receipt("stopped");
            old["message"]="已按请求停止。";
            if(recovered)old["recoveredAt"]="2000-01-01T00:00:00+00:00";
            var original=MemoryFiles.Data[StatusPath]=old.ToJsonString();
            var row=Restart();
            Check("legacy/recovered="+recovered,State(row)==(recovered?"interrupted":"stopped")&&
                (recovered?row["message"]!.ToString().Contains("未收到停止回执"):row["message"]!.ToString()=="已按请求停止。"));
            Check("legacy/read-only="+recovered,MemoryFiles.Data[StatusPath]==original);
        }
        foreach(string state in new[]{"starting","running"}){
            foreach(bool delivered in new[]{false,true}){
                MemoryFiles.Reset(state);
                MemoryFiles.FileOk=delivered;
                var c=new Controller();
                TryStop(c);
                Check("restart/"+state+"/"+delivered,State(Restart())=="interrupted");
            }
        }
        MemoryFiles.Reset(null);
        var known=new Controller{ChannelOk=true};
        known.Stop();known.Exit();
        Check("no-status/known-process",State(known.Poll())=="interrupted"&&State(Restart())=="interrupted");
        MemoryFiles.Reset(null);
        Check("no-status/no-process-evidence",State(Restart())=="unknown");
        MemoryFiles.Reset();
        Check("live-owner",!Recovery.Reconcile(Root,(_,_)=>true)&&State(JsonNode.Parse(MemoryFiles.Data[StatusPath])!.AsObject())=="running");
        MemoryFiles.Reset();
        var retry=new Controller{ChannelOk=true};
        retry.Stop();retry.Exit();
        MemoryFiles.RecoveryFailures=1;
        bool failed=false;
        try{retry.Poll();}catch(IOException){failed=true;}
        Check("recovery/keep-ownership",failed&&retry.worker!=null&&retry.Closes==0);
        Check("recovery/retry",State(retry.Poll())=="interrupted"&&retry.worker==null&&retry.Closes==1);
        MemoryFiles.Reset();
        var forged=Receipt("running");
        forged["stopSent"]=true;forged["stopWriteUnconfirmed"]=true;
        MemoryFiles.Data[StatusPath]=forged.ToJsonString();
        var s=new Controller().Poll();
        Check("worker-cannot-claim-delivery",!s.ContainsKey("stopSent")&&!s.ContainsKey("stopWriteUnconfirmed"));
    }
    static void ExitWitness(){
        string exit=Path.Combine(Folder,"worker-exit.json");
        foreach(var final in new[]{"done","stopped"})foreach(int code in new[]{2,-1073741819,0}){
            MemoryFiles.Reset();
            var ui=StartFixture();
            var row=Receipt(final);
            if(final=="done")row["outcome"]="completed";
            string original=MemoryFiles.Data[StatusPath]=row.ToJsonString();
            MemoryFiles.ExitWriteDenied=code==0;
            // The process event may consume the first status before the UI poll.
            ui.control.Exit(code);
            var first=ui.control.Poll();
            ui.UpdateStatus().GetAwaiter().GetResult();
            string name=$"exit/{final}/{code}";
            Check(name+"/no-settlement",Yes(first,"exitUnconfirmed")&&ui.lamp=="待核对"&&ui.settlements==0);
            Check(name+"/history",Yes(ui.control.Record(),"unverified")&&Yes(Restart(),"unverified"));
            Check(name+"/worker-intact",MemoryFiles.Data[StatusPath]==original);
            Check(name+"/code",code==0?!MemoryFiles.Exists(exit):
                JsonNode.Parse(MemoryFiles.Data[exit])!["exitCode"]!.GetValue<int>()==code);
        }
        MemoryFiles.Reset("done");
        foreach(string bad in new[]{"{}", "[]","not-json",
            new JsonObject{["session"]="other",["pid"]=19,["exitCode"]=0}.ToJsonString(),
            new JsonObject{["session"]=Session,["pid"]=20,["exitCode"]=0}.ToJsonString(),
            new JsonObject{["session"]=Session,["pid"]=19,["exitCode"]=false}.ToJsonString()}){
            MemoryFiles.Data[exit]=bad;
            Check("exit/malformed/"+bad,Yes(Restart(),"unverified"));
        }
        SetVersion("v0.7.9",null);
        Check("exit/legacy-history",!Yes(Restart(),"unverified"));
    }
    static void SetVersion(string version,string? flag){
        var request=Receipt("starting");
        var row=Receipt("done");
        request["clientVersion"]=version;
        row["clientVersion"]=version;
        row["outcome"]="completed";
        if(flag!=null)request["workerExitRequired"]=JsonNode.Parse(flag);
        MemoryFiles.Data[RequestPath]=request.ToJsonString();
        MemoryFiles.Data[StatusPath]=row.ToJsonString();
    }
    static string OldExit()=>new JsonObject{["session"]=Session,["pid"]=19,["exitCode"]=0}.ToJsonString();
    static string ZeroExit()=>new JsonObject{["session"]=Session,["pid"]=19,["exitCode"]=0,["runId"]=RunId}.ToJsonString();
    static bool Disputed(JsonObject row)=>Yes(row,"unverified")&&Yes(row,"exitUnconfirmed");
    static void ExitRequirements(){
        foreach(string version in new[]{"0.8.0","v0.8.1",Program.Version,"v0.10.0","1.0.0"})
        foreach(string? flag in new string?[]{null,"null","false","1","\"true\"","{}","[]","true"}){
            MemoryFiles.Reset();
            SetVersion(version,flag);
            var c=new Controller();
            var name=$"exit/require/{version}/{flag??"absent"}";
            bool old=version is "0.8.0" or "v0.8.1";
            if(old)c.activeRunId=null;
            bool bad=flag!="true";
            Check(name+"/active",Yes(c.Poll(),"active")&&!Yes(c.Record(),"unverified"));
            c.Exit();
            Check(name+"/inactive",Disputed(c.Poll())==bad&&Disputed(c.Record())==bad&&
                MemoryFiles.Data[ExitPath]==(old?OldExit():ZeroExit()));
            Check(name+"/history",Disputed(Restart())==bad);
        }
        foreach(string version in new[]{"v0.7.9","0.7.9"}){
            MemoryFiles.Reset();
            SetVersion(version,null);
            MemoryFiles.Data[ExitPath+".tmp"]="earlier";
            Check("exit/pre080/"+version+"/no-requirement",!Yes(Restart(),"unverified"));
            SetVersion(version,"true");
            Check("exit/pre080/"+version+"/explicit",Disputed(Restart()));
            MemoryFiles.Data[ExitPath]=OldExit();
            Check("exit/pre080/"+version+"/explicit-valid",!Yes(Restart(),"unverified"));
        }
    }
    static void ExitConflict(){
        foreach(var mode in new[]{"temp","final","rewrite","write-denied"}){
            MemoryFiles.Reset();
            SetVersion(Program.Version,"true");
            var ui=StartFixture();
            var name="exit/conflict/"+mode;
            string before=MemoryFiles.Data[StatusPath];
            if(mode=="temp")MemoryFiles.Data[ExitPath+".tmp"]="pending";
            if(mode is "final" or "write-denied")MemoryFiles.Data[ExitPath]=ZeroExit();
            if(mode=="write-denied")MemoryFiles.ExitWriteDenied=true;
            ui.control.Exit(mode is "final" or "rewrite"?2:0);
            Check(name+"/event",Disputed(ui.control.Poll())&&ui.control.worker==null);
            if(mode=="rewrite"){
                Check(name+"/observed-code",JsonNode.Parse(MemoryFiles.Data[ExitPath])!["exitCode"]!.GetValue<int>()==2);
                MemoryFiles.Data[ExitPath]=ZeroExit();
            }
            if(mode=="temp"){
                Check(name+"/preserve-temp",MemoryFiles.Data[ExitPath+".tmp"]=="pending"&&!MemoryFiles.Exists(ExitPath));
                MemoryFiles.Data[ExitPath]=ZeroExit();
            }
            if(mode=="final")Check(name+"/preserve-final",MemoryFiles.Data[ExitPath]==ZeroExit()&&
                JsonNode.Parse(MemoryFiles.Data[ExitPath+".tmp"])!["exitCode"]!.GetValue<int>()==2);
            ui.UpdateStatus().GetAwaiter().GetResult();
            Check(name+"/latched",Disputed(ui.control.Poll())&&Disputed(ui.control.Record())&&
                ui.lamp=="待核对"&&!ui.running&&!ui.poll.Enabled&&ui.settlements==0);
            Check(name+"/receipt",MemoryFiles.Data[StatusPath]==before&&ui.control.Closes==1);
            // A stale, matching zero-code witness without any conflict left on disk
            // is indistinguishable on reboot. Only assert cold rejection with a temp.
            if(mode is "temp" or "final")Check(name+"/restart",Disputed(Restart()));
        }
    }
    static void DuplicateKeys(){
        foreach(string extra in new[]{"\"exitCode\":1","\"exitCode\":0","\"pid\":19","\"session\":\"wrong\"","\"\\u0065xitCode\":0","\"runId\":\"stale\""}){
            MemoryFiles.Reset();
            SetVersion(Program.Version,"true");
            var ui=StartFixture();
            ui.control.Exit();
            Check("exit/duplicate/"+extra+"/before",!Yes(ui.control.Poll(),"unverified"));
            string damaged=MemoryFiles.Data[ExitPath]="{"+extra+","+ZeroExit()[1..];
            ui.UpdateStatus().GetAwaiter().GetResult();
            Check("exit/duplicate/"+extra+"/poll",ui.lamp=="待核对"&&!ui.poll.Enabled&&!ui.running&&ui.settlements==0);
            Check("exit/duplicate/"+extra+"/history",Disputed(ui.control.Record())&&Disputed(Restart())&&
                MemoryFiles.Data[ExitPath]==damaged);
        }
        foreach(string id in new[]{"20000101-000001-abc124","20000101-000002-abc125"}){
            foreach(string path in new[]{RequestPath,StatusPath,ExitPath}){
                var data=path==ExitPath?ZeroExit():MemoryFiles.Data[path];
                MemoryFiles.Data[path.Replace(Session,id)]=data.Replace(Session,id).Replace(RunId,id[^6..]+RunId[6..]);
            }
        }
        var rows=new Controller{worker=null}.Records().OfType<JsonObject>().ToArray();
        Check("exit/duplicate/other-sessions",rows.Length==3&&rows.Count(Disputed)==1&&
            rows.Count(row=>State(row)=="done"&&!Yes(row,"unverified"))==2);
    }
    static void RunIdentity(){
        var other=RunId[..^1]+"0";
        foreach(var path in new[]{RequestPath,StatusPath,ExitPath})
        foreach(string? id in new string?[]{null,"",other,RunId.ToUpperInvariant(),RunId[..31],"0"+RunId[1..]}){
            MemoryFiles.Reset();
            SetVersion(Program.Version,"true");
            var c=new Controller();
            c.Exit();
            Check("run/original/"+path+"/"+id,!Yes(c.Poll(),"unverified"));
            var obj=JsonNode.Parse(MemoryFiles.Data[path])!.AsObject();
            if(id==null)obj.Remove("runId");else obj["runId"]=id;
            MemoryFiles.Data[path]=obj.ToJsonString();
            Check("run/mismatch/"+path+"/"+id,Disputed(c.Poll())&&Disputed(c.Record())&&Disputed(Restart()));
        }
        MemoryFiles.Reset();
        SetVersion(Program.Version,"true");
        MemoryFiles.Data[ExitPath]=ZeroExit().Replace(RunId,other);
        MemoryFiles.ExitWriteDenied=true;
        var failed=new Controller();
        failed.Exit(2);
        Check("run/write-failure-old-pid",Disputed(failed.Poll())&&!MemoryFiles.Exists(ExitPath+".tmp")&&Disputed(Restart()));
        MemoryFiles.Reset();
        SetVersion(Program.Version,"true");
        var replaced=new Controller();
        replaced.Exit();
        replaced.Poll();
        foreach(var path in new[]{RequestPath,StatusPath,ExitPath})
            MemoryFiles.Data[path]=MemoryFiles.Data[path].Replace(RunId,other);
        Check("run/in-memory-identity",Disputed(replaced.Poll())&&Disputed(replaced.Record()));
        // A complete, internally consistent directory swap is outside the cold check.
        Check("run/cold-boundary",!Disputed(Restart()));
    }
    public static string[] Run(){
        RunIdentity();
        ExitWitness();
        ExitRequirements();
        ExitConflict();
        DuplicateKeys();
        foreach(bool channel in new[]{false,true})foreach(bool file in new[]{false,true})Transports(channel,file);
        foreach(var mode in new[]{"normal","warmup","lesson"})Retry(mode);
        foreach(bool sent in new[]{false,true}){
            Terminal("running",true,sent,"待核对");
            Terminal("stopped",true,sent,"已停止");
            Terminal("error",true,sent,"请接手");
            Terminal("done",true,sent,"待核对");
            Terminal("done",true,sent,"已停止",stopReceipt:true);
        }
        Terminal("done",false,false,"已结算");
        Terminal("error",false,false,"请接手");
        WindowClose();
        RecoveryCases();
        return Checks.ToArray();
    }
}
'@
$code=$fixture.Replace('//RECOVERY',($recovery -join [Environment]::NewLine)).
    Replace('//CONTROLLER',($control -join [Environment]::NewLine)).
    Replace('//SHELL',($view -join [Environment]::NewLine)).
    Replace('//NOTICE',($notice -join [Environment]::NewLine)).
    Replace('//STOPBRANCH',($prefix -join [Environment]::NewLine))
$refs=[List[MetadataReference]]::new()
$runtime=[IO.Path]::GetDirectoryName([object].Assembly.Location)
foreach($name in 'System.Private.CoreLib','System.Runtime','System.Collections','System.Linq','System.Text.Json',
    'System.Memory','System.Text.RegularExpressions','System.ComponentModel','System.ComponentModel.Primitives'){
    $refs.Add([MetadataReference]::CreateFromFile((Join-Path $runtime "$name.dll")))
}
$options=[CSharpCompilationOptions]::new([OutputKind]::DynamicallyLinkedLibrary).WithConcurrentBuild($false)
$compilation=[CSharpCompilation]::Create('StopDelivery'+[guid]::NewGuid().ToString('N'),
    [SyntaxTree[]]@([CSharpSyntaxTree]::ParseText($code)),$refs,$options)
$buffer=[IO.MemoryStream]::new()
try{
    $result=$compilation.Emit($buffer)
    if(!$result.Success){
        $errors=$result.Diagnostics | Where-Object Severity -eq Error | Select-Object -First 12
        throw ($errors -join [Environment]::NewLine)
    }
    $type=[Reflection.Assembly]::Load($buffer.ToArray()).GetType('Shell')
    $checks=$type.GetMethod('Run').Invoke($null,$null)
}finally{$buffer.Dispose()}
[ordered]@{mode='in-memory controller, recovery and shell methods with virtual transports, worker and UI'
    checks=$checks.Length; cases=$checks; sourceSha256=$hashes} | ConvertTo-Json -Depth 5
