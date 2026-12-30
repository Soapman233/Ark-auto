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
    'JointBriefing.cs' = @('WaitJointClick','HoldBriefing','RenderJoint')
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
$members.Add('string alphaModel=AlphaModel.Default;')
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
            Check("model",AlphaModel.Matches(p,AlphaModel.Default));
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
$members.Add(@'
    public static string[] RunTacticTests(){
        var cases=new List<string>();
        foreach(var device in new[]{"pc","adb"})
        foreach(var issue in new[]{"战术读秒疑似停滞，未继续点击，请检查当前画面",
            "战术选择未确认，停止重试","战术提交缺少同任务的限时点击回执",
            "战术原生任务或点击已失败，禁止继续确认","战术整备余时不足，停止点击",
            "战术选择后整备与原对局不符，已停止接管","拒绝重复或未知的战术输入"}){
            var row=SupplyRow("error",issue,false,device);
            var r=RecoveryNotice(row,false,sessionId,device,"joint",Program.Version,Program.BuildId(packageRoot));
            if(r.Label!="战术待核对" || r.Settle || !r.Advice.StartsWith(issue) ||
               !r.Advice.Contains("勿重复提交") || r.Advice.Contains("重新接管"))throw new Exception(r.Advice);
            foreach(var variant in new[]{"stopping","active","wrong","uncertain","stop","suffix"}){
                var x=(JsonObject)row.DeepClone();
                if(variant=="active")x["active"]=true;
                if(variant=="wrong")x["session"]="older";
                if(variant=="uncertain")x["exitUnconfirmed"]=true;
                if(variant=="stop")x["stopReason"]="停止请求";
                if(variant=="suffix")x["message"]=issue+"？";
                if(RecoveryNotice(x,variant=="stopping",sessionId,device,"joint",Program.Version,
                     Program.BuildId(packageRoot)).Label==r.Label)throw new Exception(variant);
            }
            cases.Add(device+" "+issue);
        }
        foreach(var device in new[]{"pc","adb"}){
            void Check(string name,bool ok){
                var key="tactic/"+device+"/"+name;
                if(!ok)throw new Exception(key);
                cases.Add(key);
            }
            const string issue="战术选择未确认，停止重试";
            JsonObject Progress(string stage="pick"){
                var row=SupplyRow("error",issue,false,device);
                row["round"]=8;
                row["tacticProgress"]=new JsonObject{["commandId"]="private-id",["round"]=9,["slot"]=5,["stage"]=stage};
                return row;
            }
            (string Label,string Advice,bool Settle) Notice(JsonObject row,bool stopping=false)=>
                RecoveryNotice(row,stopping,sessionId,device,"joint",Program.Version,Program.BuildId(packageRoot));
            foreach(var (stage,tip) in new[]{("checking","尚未核实选牌请求"),("pick","已记录选牌请求，确认结果待查"),
                ("confirm","已记录确认请求，结果未核实"),("submitted","战术提交有回执，尚未核实是否返回整备")}){
                var ui=SupplyWindow(device);
                var row=Progress(stage);
                row["active"]=true;
                ui.Tick(row);
                Check(stage+"/waiting",ui.running&&!ui.Desc.Text.Contains(tip));
                row["active"]=false;
                ui.Tick(row);
                var text=ui.Desc.Text;
                Check(stage+"/exit",!ui.running&&ui.lamp=="战术待核对"&&text.Contains("第 9 回合战术，第 6 格")&&
                    text.Contains(tip)&&text.Contains("勿重复提交")&&!text.Contains("重新接管")&&!text.Contains("private-id")&&
                    ui.entries.Contains("错误详情　"+issue)&&ui.closes==0&&ui.control.samples==0);
            }
            foreach(var variant in new[]{"request","focus","stopReason","no-receipt"}){
                var row=Progress();
                if(variant!="no-receipt")row["state"]="stopped";
                if(variant=="focus")row["message"]="游戏窗口已失焦或变更，已停止";
                if(variant=="request"){row["message"]="已收到停止请求";row["shopInterruptions"]=1;}
                if(variant=="stopReason")row["stopReason"]="停止通道异常";
                var r=Notice(row,variant=="no-receipt");
                var tip=variant switch {
                    "request"=>"勿重复购买","focus"=>"游戏窗口已失焦","stopReason"=>"停止通道异常",_=>"未收到停止回执"
                };
                Check(variant,!r.Settle&&r.Label=="已停止"&&r.Advice.Contains(tip)&&r.Advice.Contains("已记录选牌请求")&&
                    r.Advice.Contains("勿重复提交")&&!r.Advice.Contains("重新接管"));
            }
            foreach(var (variant,key,value) in new (string,string,JsonNode?)[]{
                ("round-low","round",0),("round-high","round",16),("round-float","round",JsonNode.Parse("9.0")),
                ("slot-low","slot",-1),("slot-high","slot",6),("slot-string","slot","5"),
                ("blank","commandId"," "),("missing","commandId",null),("unknown","stage","ok"),
                ("extra","extra",true),("wrong-type","stage",new JsonArray()),("null","",null)}){
                var row=Progress();
                if(key=="")row["tacticProgress"]=null;
                else if(value==null)row["tacticProgress"]!.AsObject().Remove(key);
                else row["tacticProgress"]![key]=value;
                var r=Notice(row);
                Check(variant,!r.Settle&&r.Label=="战术待核对"&&r.Advice.Contains("战术进度未核实")&&
                    r.Advice.Contains("勿重复提交")&&!r.Advice.Contains("格")&&!r.Advice.Contains("private-id"));
            }
            foreach(var key in new[]{"session","buildId","clientVersion","device","mode","unverified","exitUnconfirmed",
                "active","done","supply","ready"}){
                var row=Progress();
                if(key is "unverified" or "exitUnconfirmed" or "active")row[key]=true;
                else if(key=="done"){row["state"]="done";row["outcome"]="completed";}
                else if(key=="supply")row["message"]=unknownTurn;
                else if(key=="ready")row["readyInterruption"]=new JsonObject();
                else row[key]="other";
                var r=Notice(row);
                Check(key,r.Label!="战术待核对"&&!r.Advice.Contains("已记录选牌请求")&&
                    (key!="supply"||r.Advice.Contains("请手动选择道具"))&&(key!="ready"||r.Advice.Contains("就绪")));
            }
            var battle=SupplyWindow(device);
            var running=SupplyRow("running","正在战斗",true,device);
            running["updatedAt"]="2026-12-30T10:00:11.123+08:00";
            battle.Tick(running);
            Check("milliseconds",battle.running&&battle.CoreLine.Text.Contains("上次回执 10:00:11"));
        }
        return cases.ToArray();
    }
    public static string[] RunPreparationTests(){
        var checks=new List<string>();
        void Check(string key,bool ok){
            if(!ok)throw new Exception("preparation/"+key);
            checks.Add("preparation/"+key);
        }
        const string stopped="已收到停止请求";
        const string swap="已发送手势，未核实同回合手牌移出、目标干员及场上人数";
        const string blocked="已阻止重复点选未确认的商店卡牌";
        const string popup="Purchase confirmation did not open for engine slot 2; no confirmation sent";
        const string clock="两次整备倒计时与识别间隔不符，未提交就绪，请核对当前画面";
        const string spectator="检测到正在观战，请手动点「返回战场」回到本人整备页后重新读取。";
        const string spectatingAfter="就绪后检测到观战画面，未确认本人本轮就绪，勿重复点击";
        const string slowButton="就绪按钮复核已超时，已停止输入";
        const string timeout="多人就绪回执超时，未能核实本轮就绪，不重复提交";
        const string focus="游戏窗口已失焦或变更，已停止";
        foreach(string device in new[]{"pc","adb"}){
            JsonObject Failure(string reason,string input,string stage){
                var row=SupplyRow("error",reason,false,device);
                row["round"]=9;row["modeId"]="mode_multi_abyss";row["unverifiedReady"]=1;
                row["readyInterruption"]=new JsonObject{["game"]=1,["round"]=9,["mode"]="mode_multi_abyss",
                    ["input"]=input,["stage"]=stage};
                return row;
            }
            foreach(var (key,reason,why) in new[]{
                ("clock",clock,"识别间隔不符"),("rise","整备倒计时回退，未提交就绪","倒计时回退"),
                ("spectator",spectator,"观战画面"),("timeout",timeout,"就绪回执超时"),
                ("spectating-after",spectatingAfter,"观战画面"),("slow-button",slowButton,"按钮复核超时"),
                ("reconnect","断线重连超时，未识别到对局画面","等待连接恢复"),
                ("cancel","检测到本轮已就绪，未继续接管，请核对游戏画面","取消准备"),
                ("waiting","本轮没有已核实的多人就绪回执，未进入战斗等待","未核实本人")}){
                var context=SupplyRow("error",reason,false,device);
                var ui=SupplyWindow(device);
                ui.Tick(context);
                var history=HistoryNotice(HistoryRow(context));
                Check(device+"/"+key+"/no-proof",!ui.running&&ui.lamp=="请接手"&&ui.Desc.Text.Contains(why)&&
                    history.Contains(why)&&history.Contains("勿重复点击")&&!ui.Desc.Text.Contains("重新接管")&&
                    !ui.entries.Any(a=>a.Contains("手动点")||a.Contains("已发出")||a.Contains("点击前中止"))&&
                    !history.Contains("手动点")&&ui.control.samples==0&&ui.closes==0);
            }
            foreach(var (key,reason,input,stage,why) in new[]{
                ("aborted",clock,"not_sent","aborted","点击前中止"),
                ("sent",timeout,"sent","click","已发出就绪点击，结果未确认"),
                ("confirmed",timeout,"sent","confirm","已发出就绪和确认点击，结果未确认"),
                ("conflict",clock,"sent","click","已发出就绪点击，结果未确认"),
                ("observer",spectator,"not_sent","aborted","点击前中止"),
                ("observer-after",spectatingAfter,"sent","click","已发出就绪点击，结果未确认"),
                ("slow",slowButton,"not_sent","aborted","点击前中止"),
                ("unknown",timeout,"unknown","action_started","就绪输入和回合结果待核对")}){
                foreach(var stop in new[]{"error","requested","focus","unconfirmed"}){
                    var row=Failure(reason,input,stage);
                    if(stop is "requested" or "focus"){
                        row["state"]="stopped";
                        row["message"]=stop=="requested"?stopped:focus;
                    }
                    var r=RecoveryNotice(row,stop=="unconfirmed",sessionId,device,"joint",Program.Version,Program.BuildId(packageRoot));
                    var history=HistoryNotice(HistoryRow(row));
                    Check(device+"/"+key+"/"+stop,!r.Settle&&r.Label==(stop=="error"?"请接手":"已停止")&&
                        r.Advice.Contains(why)&&history.Contains(why)&&r.Advice.Contains("勿重复点击")&&
                        !r.Advice.Contains("重新接管")&&!history.Contains("手动点")&&
                        (stop!="focus"||r.Advice.Contains(focus)&&history.Contains(focus))&&
                        (stop!="unconfirmed"||r.Advice.Contains("未收到停止回执"))&&
                        (input!="sent"||!r.Advice.Contains("未提交")&&!history.Contains("未提交")));
                }
            }
            foreach(var key in new[]{"foreign","active","unverified","exitUnconfirmed","missing","extra","time-only"}){
                var row=Failure(timeout,"sent","click");
                var sample=new JsonObject{["hudSeconds"]=new JsonArray(83,20),["hudGapMs"]=250};
                if(key=="foreign")row["session"]="other";
                if(key is "active" or "unverified" or "exitUnconfirmed")row[key]=true;
                if(key=="extra")row["readyInterruption"]!["rejectedHud"]=sample;
                if(key is "missing" or "time-only"){row.Remove("readyInterruption");row["message"]="未知异常";}
                if(key=="time-only")row["rejectedHud"]=sample;
                var r=RecoveryNotice(row,false,sessionId,device,"joint",Program.Version,Program.BuildId(packageRoot));
                Check(device+"/guard/"+key,!r.Settle&&!r.Advice.Contains("已发出")&&!r.Advice.Contains("点击前中止")&&
                    !r.Advice.Contains("重新接管")&&!r.Advice.Contains("83")&&
                    (key!="active"||r.Advice.Length==0));
            }
        }
        foreach(var (input,stage,tip) in new[]{
            ("not_sent","aborted","点击前中止"), ("not_sent","before_task","点击前中止"),
            ("sent","click","已发出就绪点击"), ("sent","confirm","已发出就绪和确认点击"),
            ("not_requested","distinct_frame","未取得两张独立"), ("unknown","task","就绪输入和回合结果待核对")}){
            var ui=SupplyWindow();
            var row=SupplyRow("error","未能确认就绪",true);
            row["round"]=5;row["modeId"]="mode_multi_funny";
            if(input!="not_requested")row["unverifiedReady"]=1;
            row["unverifiedDeployments"]=1;
            row["readyInterruption"]=new JsonObject{["game"]=0,["round"]=5,["mode"]="mode_multi_funny",
                                                        ["input"]=input,["stage"]=stage};
            ui.Tick(row);
            Check(stage+"/wait",ui.running&&ui.lamp=="等待退出"&&!ui.Desc.Text.Contains(tip));
            row["active"]=false;
            ui.Tick(row);
            Check(stage+"/exit",!ui.running&&ui.lamp=="请接手"&&ui.Desc.Text.Contains(tip)&&
                ui.control.samples==0&&ui.closes==0);
            Check(stage+"/history",HistoryNotice(HistoryRow(row)).Contains(tip));
            if(input!="sent")continue;
            foreach(var mode in new[]{"mode_multi_normal","mode_multi_hard","mode_multi_abyss","mode_multi_other"}){
                var alternate=(JsonObject)row.DeepClone();
                alternate["modeId"]=mode;
                alternate["readyInterruption"]!["mode"]=mode;
                Check(stage+"/"+mode,HistoryNotice(HistoryRow(alternate)).Contains(tip)==(mode!="mode_multi_other"));
            }
            foreach(var key in new[]{"round","modeId","unverifiedReady","recoveredAt","unbound"}){
                var old=(JsonObject)row.DeepClone();
                if(key=="unbound")old["readyInterruption"]!["game"]=false;
                else if(key=="modeId"||key=="recoveredAt")old[key]="other";
                else old[key]=4;
                Check(stage+"/"+key,!HistoryNotice(HistoryRow(old)).Contains(tip));
            }
        }
        foreach(var (name,error,tip) in new[]{("swap",swap,"勿重复拖动"),("blocked",blocked,"勿重复购买"),
                                                ("paid","付费刷新后余额和货格未变化，已阻止再次付费，请核对商店","勿重复刷新"),
                                                ("unread","刷新报价或余额未核实，未执行交易","已在刷新前停止"),
                                                ("native","未能核实当前刷新价格、余额或时限，已停止刷新，请核对商店","已在刷新前停止"),
                                                ("nativeResult","刷新回执与当前整备不符，请手动核对商店","勿重复刷新"),
                                                ("conflict","刷新报价、店级或余额与本轮决策不符，未执行交易","已在刷新前停止"),
                                                ("popup",popup,"勿重复购买")}){
            var ui=SupplyWindow();
            var row=SupplyRow("error",error,true);
            row["verifiedDeployments"]=1;
            row["unverifiedDeployments"]=1;
            ui.Tick(row);
            Check(name+"/wait",ui.running&&ui.lamp=="等待退出"&&!ui.Desc.Text.Contains(tip));
            row["active"]=false;
            string before=row.ToJsonString();
            ui.Tick(row);
            Check(name+"/exit",!ui.running&&ui.lamp=="请接手"&&ui.Desc.Text.Contains(tip)&&
                ui.entries.Contains("错误详情　"+error)&&ui.control.samples==0&&ui.closes==0);
            Check(name+"/history",HistoryNotice(HistoryRow(row)).Contains(tip)&&before==row.ToJsonString());
        }
        foreach(var (key,value) in new (string,JsonNode?)[]{("one",1),("zero",0),("negative",-1),
                ("string","1"),("flag",true),("missing",null)}){
            var row=SupplyRow("stopped",stopped);
            if(value!=null)row["shopInterruptions"]=value;
            row["shopReconciled"]=1;
            var ui=SupplyWindow(early:row);
            Check("stop/"+key,ui.lamp=="已停止"&&ui.Desc.Text.Contains("不会自动恢复")&&
                ui.Desc.Text.Contains("勿重复购买")==(key=="one")&&
                HistoryNotice(HistoryRow(row)).Contains("勿重复购买")==(key=="one"));
        }
        foreach(var (name,text,expected) in new[]{
            ("rescan","棋盘、手牌和道具已核对，继续整备","购卡结果仍需核对"),
            ("guard","已阻止重复购卡并就绪","本回合已就绪"),
            ("facing","调阵方向未确认，重新读取棋盘","请勿重复拖动")}){
            var ui=SupplyWindow();
            var row=SupplyRow("running",text,true);
            ui.Tick(row);
            ui.Tick(row);
            Check(name+"/progress",ui.running&&ui.entries.Count(t=>t.Contains(expected))==1&&Val(row,"message")==text);
            var old=HistoryRow(row);old["state"]="unknown";
            Check(name+"/unknown",HistoryNotice(old).Contains("未收到结束回执")&&!HistoryNotice(old).Contains(text));
        }
        foreach(string state in new[]{"running","done","error","interrupted","unknown","stopped"}){
            var row=Receipt(state);
            row["reverseSummary"]="倒转购入 · 诗怀雅";
            row["reverseTrades"]=2;
            var summary=ReverseMetrics(row);
            bool plan=state is "running" or "done";
            Check("reverse/"+state,summary.Contains("已核实 2 次")&&
                  summary.Contains("倒转购入")==plan&&summary.Contains("勿重复买卖")!=plan);
        }
        var stale=SupplyRow("error",swap);stale["session"]="previous";
        var other=SupplyWindow();other.Tick(stale);
        Check("wrong-session",!other.Desc.Text.Contains("勿重复拖动"));
        var solo=Receipt("stopped",stopped);solo["shopInterruptions"]=1;
        Check("solo",!Decide(solo).Advice.Contains("勿重复购买")&&HistoryNotice(solo)==stopped);
        var supply=SupplyRow();supply["shopInterruptions"]=1;
        var handoff=SupplyWindow(early:supply);
        Check("supply",handoff.Desc.Text.Contains("请手动选择道具")&&!handoff.Desc.Text.Contains("勿重复购买"));
        return checks.ToArray();
    }
'@)
$code = $fixture.Replace('// INSERT_SHELL_METHODS', ($members -join [Environment]::NewLine))
$trees = [SyntaxTree[]]@([CSharpSyntaxTree]::ParseText($code),
    [CSharpSyntaxTree]::ParseText([IO.File]::ReadAllText((Join-Path $shellDir 'AlphaModel.cs'))))
$refs = [List[MetadataReference]]::new()
$runtimeDir = [IO.Path]::GetDirectoryName([object].Assembly.Location)
foreach ($assembly in 'System.Private.CoreLib','System.Runtime','System.Collections','System.Linq','System.Text.Json','System.Memory','System.Security.Cryptography') {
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
    $cases += $type.GetMethod('RunPreparationTests').Invoke($null,$null)
    $cases += $type.GetMethod('RunTacticTests').Invoke($null,$null)
} finally {
    $buffer.Dispose()
}
[ordered]@{
    mode = 'in-memory Shell methods with simulated controller, UI, and timer'
    checks = $cases.Length
    cases = $cases
    sourceSha256 = $hashes
} | ConvertTo-Json -Depth 5
