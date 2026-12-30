using System.Windows;
using System.Windows.Shell;

namespace ArkAuto;

public partial class Shell
{
    string runSession="",runMode="",runDevice="";
    bool stopRequested,updatingStatus,attachmentReported;
    TaskbarItemInfo? handoffBadge;
    (string Text,JsonNode? Round)? pendingSupply;

    static bool Exited(JsonObject row)=>row["active"] is JsonValue active&&active.TryGetValue<bool>(out var value)&&!value;
    static bool ReportFlag(JsonNode row,string key)=>row[key] is JsonValue item&&item.TryGetValue<bool>(out var value)&&value;
    static bool Unverified(JsonNode? row)=>row is JsonObject obj&&obj["unverified"] is {} flag&&
        (flag is not JsonValue item||!item.TryGetValue<bool>(out var value)||value);
    static string ReportText(JsonObject row,string key)=>row[key] is JsonValue item&&item.TryGetValue<string>(out var value)?value:"";
    JsonObject ReportStyle(string id)=>styles.OfType<JsonObject>().FirstOrDefault(x=>Val(x,"id")==id)
        ??new JsonObject{["id"]=id,["name"]="未知流派"};

    void TrackRun(JsonObject result,string mode)
    {
        runSession=ReportText(result,"session");
        runDevice=Device;runMode=mode;
        stopRequested=attachmentReported=false;lastReport="";
        running=!Exited(result);
        if(handoffBadge!=null&&TaskbarItemInfo==handoffBadge)TaskbarItemInfo=null;
        handoffBadge=null;
        pendingSupply=null;
        if(running)ObserveSupplyExit(result);
    }

    // Before the first worker write the controller can only report an active
    // process. Once a real report arrived, losing it cancels this run's opt-in.
    void ObserveAttachment(JsonObject row)
    {
        if(!captureAfterSupply||jointPlan!=null)return;
        var state=ReportText(row,"state");
        if(!ReportFlag(row,"active")||Unverified(row)||ReportText(row,"session")!=runSession||
           (state==""?attachmentReported:!CurrentRun(row)||state is not ("starting" or "running" or "error")))
            captureAfterSupply=false;
        if(state!="")attachmentReported=true;
    }

    // Status identifies the worker. History also checks the request directory.
    // Neither lookup here can recover fields replaced upstream.
    static bool MatchesRun(JsonObject row,string session,string device,string mode,string version,string buildId)=>
        !string.IsNullOrWhiteSpace(session)&&!string.IsNullOrWhiteSpace(version)&&!string.IsNullOrWhiteSpace(buildId)&&
        device is ("pc" or "adb")&&mode is ("solo" or "joint")&&ReportText(row,"session")==session&&
        ReportText(row,"device")==device&&ReportText(row,"mode")==mode&&ReportText(row,"clientVersion")==version&&
        ReportText(row,"buildId")==buildId&&!Unverified(row);

    const string SupplyAdvice="队友选择时请等待。轮到自己且确认尚未提交时，请手动选择道具并确认到账。\n已提交或无法确定时请勿补点，勿重复提交。";
    const string StoppedAdvice="已停止接管，不会自动恢复。请核对游戏画面和最后一次操作，勿重复操作。";
    const string PreviousSupply="\n停止前记录（仅供核对）　";
    const string PurchaseAdvice="购卡结果待核对。请先检查资金、手牌和确认框，勿重复购买。";
    static bool RequestedStop(string text)=>text is "已收到停止请求" or "已按请求停止。";
    static bool PlainStop(JsonObject row)=>ReportText(row,"state")=="stopped"&&
        RequestedStop(ReportText(row,"message"))&&row["stopReason"]==null;
    static string StopDetails(JsonObject row)=>
        ReportText(row,"mode")=="joint"&&row["shopInterruptions"] is JsonValue n&&n.TryGetValue<int>(out var count)&&count>0
            ?StoppedAdvice+"\n本局有选卡未确认记录。请核对余额、手牌和确认框，勿重复购买。"
            :StoppedAdvice;
    static bool TacticError(string message)=>message is
        "战术读秒疑似停滞，未继续点击，请检查当前画面" or "战术选择余时不足，未继续点击" or
        "战术选择余时不足，停止点击" or "战术整备余时不足，停止点击" or
        "战术选择未确认，停止重试" or "战术提交缺少同任务的限时点击回执" or
        "战术倒计时或操作顺序未核实，已停止选牌" or "战术倒计时回退，已停止选牌" or
        "未确认本人决策轮次或六张战术牌，未点击" or "本轮已尝试选战术，不重复提交" or
        "战术选择读秒记录不一致，停止重试" or "多人战术回执与提交记录不符，已停止整备" or
        "战术原生任务或点击已失败，禁止继续确认" or "战术倒计时起点或时限已变化，停止点击" or
        "战术整备起点、回合或待提交操作已变化，停止点击" or "战术点击任务、时限或次序不符" or
        "战术选项或对局已变化，停止点击" or "战术点击时钟异常" or "战术输入与已选目标不符" or
        "战术选择后整备与原对局不符，已停止接管" or "拒绝重复或未知的战术输入";
    static string TacticProgressAdvice(JsonObject row)
    {
        const string review="请核对选牌高亮、确认框和战术效果，勿重复提交。";
        const string unclear="战术进度未核实。"+review;
        // The draft can target the next round while the report still shows the previous one.
        if(row["tacticProgress"] is not JsonObject {Count:4} p||string.IsNullOrWhiteSpace(ReportText(p,"commandId"))||
           p["round"] is not JsonValue r||!r.TryGetValue<int>(out var round)||round is <1 or >15||
           p["slot"] is not JsonValue s||!s.TryGetValue<int>(out var slot)||slot is <0 or >5)return unclear;
        var progress=ReportText(p,"stage") switch {
            "checking"=>"尚未核实选牌请求。",
            "pick"=>"已记录选牌请求，确认结果待查。",
            "confirm"=>"已记录确认请求，结果未核实。",
            "submitted"=>"战术提交有回执，尚未核实是否返回整备。",
            _=>""
        };
        return progress==""?unclear:$"第 {round} 回合战术，第 {slot+1} 格。{progress}\n{review}";
    }
    static string ReadyInterruption(JsonObject row)
    {
        if(!row.ContainsKey("readyInterruption"))return "";
        const string unclear="就绪输入和回合结果待核对。请查看游戏中的就绪状态和倒计时，勿重复点击。";
        static bool Number(JsonObject o,string name,out int n){
            n=0;return o[name] is JsonValue v&&v.TryGetValue<int>(out n);
        }
        if(row["readyInterruption"] is not JsonObject info||info.Count!=5||
           !Number(info,"round",out var round)||round is <1 or >15||
           !Number(row,"round",out var current)||current!=round||
           !Number(info,"game",out var game)||game<0||
           ReportText(info,"mode") is not ("mode_multi_funny" or "mode_multi_normal" or "mode_multi_hard" or "mode_multi_abyss")||
           row.ContainsKey("modeId")&&ReportText(row,"modeId")!=ReportText(info,"mode")||
           row["outcome"]!=null||row["recoveredAt"]!=null||ReportFlag(row,"exitUnconfirmed")||
           row.ContainsKey("active")&&!Exited(row))return unclear;
        var input=ReportText(info,"input");
        var stage=ReportText(info,"stage");
        var prefix=$"第 {round} 回合";
        if(input=="not_requested"&&stage=="distinct_frame"&&
            Number(row,"unverifiedDeployments",out var deploy)&&deploy==1&&!row.ContainsKey("unverifiedReady"))
            return prefix+"未取得两张独立且一致的整备画面。本次未拖动手牌或请求就绪，请核对在场人数和倒计时。";
        if(!Number(row,"unverifiedReady",out var count)||count!=1)return unclear;
        return (input,stage) switch {
            ("not_sent","aborted" or "before_task")=>prefix+"的就绪流程在点击前中止。请核对当前回合、倒计时和就绪状态，勿重复点击。",
            ("sent","click")=>prefix+"已发出就绪点击，结果未确认。请检查确认框和战斗画面，勿重复点击。",
            ("sent","confirm")=>prefix+"已发出就绪和确认点击，结果未确认。请核对战斗画面，勿重复点击。",
            _=>unclear
        };
    }
    // A rejected HUD can accompany a successful native click. Only the bound
    // five-field interruption describes input. Error text supplies context.
    static string JointContext(string message)=>message switch {
        "两次整备倒计时与识别间隔不符，未提交就绪，请核对当前画面"=>"两次整备倒计时与识别间隔不符。",
        "整备倒计时回退，未提交就绪"=>"整备倒计时回退。",
        "多人就绪回执超时，未能核实本轮就绪，不重复提交"=>"就绪回执超时。",
        "就绪按钮复核已超时，已停止输入"=>"就绪按钮复核超时，请核对剩余时间。",
        "就绪后检测到观战画面，未确认本人本轮就绪，勿重复点击" or
        "检测到正在观战，请手动点「返回战场」回到本人整备页后重新读取。"=>"检测到观战画面，队友的就绪状态不能代表本人。",
        "检测到本轮已就绪，未继续接管，请核对游戏画面"=>"画面出现「取消准备」，请勿取消就绪。",
        "断线重连超时，未识别到对局画面"=>"断线重连超时，请等待连接恢复。",
        "多人等待画面未核实，已停止接管，请检查本轮就绪状态" or
        "本轮没有已核实的多人就绪回执，未进入战斗等待"=>"等待战斗时未核实本人本轮就绪状态。",
        _=>""
    };
    static string JointInterruption(JsonObject row)
    {
        var context=JointContext(ReportText(row,"message"));
        var input=ReadyInterruption(row);
        if(input.Length>0)return context+input;
        if(context.Length>0)return context+"请核对本人回合和就绪状态，勿重复点击。";
        return row["unverifiedReady"] is JsonValue n&&n.TryGetValue<int>(out var count)&&count>0&&
               !row.ContainsKey("tacticProgress")&&!TacticError(ReportText(row,"message"))&&
               PreparationError(ReportText(row,"message"))==""
            ?"本局有未确认的就绪记录。请核对当前回合和就绪状态，勿重复点击。":"";
    }
    static string PreparationError(string message)=>message switch {
        "未能核实当前刷新价格、余额或时限，已停止刷新，请核对商店"=>
            "已在刷新前停止。请核对本轮时限、商店等级、刷新价格和余额。",
        "刷新回执与当前整备不符，请手动核对商店"=>
            "刷新结果尚未核实。请先核对商店与余额，勿重复刷新。",
        "刷新报价或余额未核实，未执行交易" or "刷新报价、店级或余额与本轮决策不符，未执行交易"=>
            "已在刷新前停止。请核对商店等级、刷新价格和余额。",
        "付费刷新后余额和货格未变化，已阻止再次付费，请核对商店"=>
            "上次刷新结果未确认，已拦住再次付费。请核对余额和新货格，勿重复刷新。",
        "已阻止重复点选未确认的商店卡牌"=>"已阻止重复选卡。请核对余额、手牌和确认框，勿重复购买。",
        "已发送手势，未核实同回合手牌移出、目标干员及场上人数"=>
            "已发送部署手势，结果未确认。请核对场上干员、空位和手牌，勿重复拖动。",
        _ when message.StartsWith("Purchase confirmation did not open",StringComparison.Ordinal)=>PurchaseAdvice,
        _=>""
    };
    bool CurrentRun(JsonObject row)=>MatchesRun(row,runSession,runDevice,runMode,Program.Version,Program.BuildId(packageRoot));
    // These older errors name the screen, but establish neither turn nor submission.
    static bool LegacySupply(string text)=>text is "Timed out waiting for the next screen after equipmentSelection"
        or "No equipment offer could be identified" or "机密商店无法核实本人选择，请接手"
        or "未核实本人回合和六张装备，未点击";
    static bool SupplyText(string text)=>text.StartsWith("道具补给",StringComparison.Ordinal)||LegacySupply(text);
    static string SupplyCause(JsonObject row)
    {
        if(Unverified(row)||ReportText(row,"mode")!="joint")return "";
        var state=ReportText(row,"state");
        var stop=ReportText(row,"stopReason");
        if(state=="done")return SupplyText(stop)?stop:"";
        if(state is not ("error" or "stopped"))return "";
        var message=ReportText(row,"message");
        return SupplyText(message)?message:SupplyText(stop)?stop:"";
    }

    static bool PendingExit(JsonObject row)=>ReportText(row,"state") is "done" or "stopped" or "error" or "interrupted" or "unknown";

    // Never promote an earlier error to a live instruction. Controller.Status
    // temporarily masks the message while a user stop is in progress.
    void ObserveSupplyExit(JsonObject row)
    {
        if(!ReportFlag(row,"active")||ReportText(row,"state") is not ("error" or "stopped")||!CurrentRun(row)){
            pendingSupply=null;
            return;
        }
        var cause=SupplyCause(row);
        if(cause.Length>0){
            pendingSupply=(cause,row["round"]?.DeepClone());
            return;
        }
        var masked=stopRequested&&row["stopReason"]==null&&(ReportFlag(row,"stopWriteUnconfirmed")||
            ReportFlag(row,"stopSent")||ReportText(row,"message")=="已请求停止，等待进程退出…");
        if(!(masked||PlainStop(row))||!SameSupplyRound(row))pendingSupply=null;
    }

    bool SameSupplyRound(JsonObject row)=>pendingSupply?.Round==null||row["round"]==null||
        JsonNode.DeepEquals(pendingSupply.Value.Round,row["round"]);

    // Prewarm may invite matching. A supply error must never invite input
    // before the controller explicitly confirms that the worker has exited.
    bool CanShowProgress(JsonObject row)
    {
        ObserveSupplyExit(row);
        var supply=SupplyText(ReportText(row,"message"))||SupplyText(ReportText(row,"stopReason"));
        if(Unverified(row)||supply&&(SupplyCause(row)==""||!CurrentRun(row))){
            Brief.Text="回执待核对";
            Desc.Text="尚未确认控制进程退出，请勿重复操作。";CoreLine.Text="";
            return false;
        }
        // RenderJoint can consume a terminal receipt before UpdateStatus renders details.
        if(jointPlan!=null&&PendingExit(row))RenderRunDetails(row,true);
        return !ReportFlag(row,"waitingBriefing")||jointPlan!=null&&runMode=="joint"&&CurrentRun(row);
    }

    bool HistoryConfirms(JsonArray records)
    {
        var matches=records.OfType<JsonObject>().Where(row=>ReportText(row,"session")==runSession).Take(2).ToArray();
        if(matches.Length!=1)return false;
        var row=matches[0];
        return MatchesRun(row,runSession,runDevice,runMode,Program.Version,Program.BuildId(packageRoot))&&
            ReportText(row,"state")=="done"&&ReportText(row,"outcome")=="completed"&&
            row["stopReason"]==null&&(row["active"]==null||Exited(row));
    }

    internal static (string Label,string Advice,bool Settle) RecoveryNotice(
        JsonObject s,bool stopping,string session,string device,string mode,string version,string buildId)
    {
        if(!Exited(s))return ("","",false);
        const string review="请核对游戏画面和「运行记录」，勿重复操作。";
        const string read=" 如需重新接管，请先在本局整备页点「读取本局」核对。";
        if(ReportFlag(s,"exitUnconfirmed"))
            return ("待核对","控制进程退出异常或缺少正常退出记录。"+review,false);
        if(Unverified(s))return ("待核对","无法核实本次任务的回执。"+review,false);
        var state=ReportText(s,"state");
        var reason=ReportText(s,"message");
        var stop=ReportText(s,"stopReason");
        if(SupplyText(reason)||SupplyText(stop)){
            var supply=SupplyCause(s);
            if(supply==""||!MatchesRun(s,session,device,mode,version,buildId))
                return ("待核对","无法核实本次任务的回执。"+review,false);
            if(state=="done")
                return ("已停止","已收到结算回执，请在「运行记录」核对结果，勿重复操作。\n退出前记录　"+stop,false);
            var detail=reason.Length>0?reason:supply;
            if(stop.Length>0&&!detail.Contains(stop,StringComparison.Ordinal))detail+="\n"+stop;
            if(stopping&&state=="error"&&s["stopReason"]==null)
                return ("已停止","控制进程已退出，未收到停止回执。请核对本局画面，勿重复操作。"+PreviousSupply+detail,false);
            if(stopping||RequestedStop(reason)||RequestedStop(stop))
                return ("已停止",StoppedAdvice+PreviousSupply+detail,false);
            var context=supply.StartsWith("道具补给由队友决策中，",StringComparison.Ordinal)
                ?"上次画面为队友决策，请核对当前回合。"
                :LegacySupply(supply)?"无法核实道具补给的选择轮次和提交结果。":"请查看游戏画面。";
            return (state=="stopped"||s["stopReason"]!=null?"已停止":"请接手",
                "助手已停止接管。"+context+"\n"+SupplyAdvice+"\n退出前记录　"+detail,false);
        }
        if(state=="done"&&!MatchesRun(s,session,device,mode,version,buildId))
            return ("待核对","结算回执与本次任务无法核对。"+review,false);
        if((state=="stopped"||s["stopReason"]!=null)&&!MatchesRun(s,session,device,mode,version,buildId))
            return ("待核对","无法核实本次任务的停止回执。"+review,false);
        var jointExit=state is ("error" or "stopped")&&mode=="joint";
        var tactic=jointExit&&s.ContainsKey("tacticProgress")&&!s.ContainsKey("readyInterruption");
        var ready=jointExit&&!tactic?JointInterruption(s):"";
        if(tactic||ready.Length>0){
            if(!MatchesRun(s,session,device,mode,version,buildId))
                return ("待核对","无法核实本次任务的回执。"+review,false);
            var advice=tactic?JointContext(reason)+TacticProgressAdvice(s):ready;
            if(!stopping&&state=="error"&&s["stopReason"]==null)
                return (ready.Length>0?"请接手":"战术待核对",advice,false);
            var detail=state=="error"&&s["stopReason"]==null
                ?"控制进程已退出，未收到停止回执。":StopDetails(s);
            if(reason.Length>0&&!RequestedStop(reason)&&JointContext(reason)=="")detail+="\n"+reason;
            if(stop.Length>0&&stop!=reason)detail+="\n"+stop;
            return ("已停止",detail+"\n"+advice,false);
        }
        if(PlainStop(s))return ("已停止",StopDetails(s),false);
        if(stopping&&state=="stopped"&&reason.Length>0&&s["stopReason"]==null)
            return ("已停止",StoppedAdvice+"\n停止原因　"+reason,false);
        if(state is not ("done" or "stopped" or "error"))
            return ("待核对","任务已退出，未能核实结束回执。"+review,false);
        if(stopping&&state=="done"&&s["stopReason"]==null)
            return ("待核对","已收到结算回执，未收到停止回执。"+review,false);
        if((state=="stopped"&&stopping)||s["stopReason"]!=null){
            var cause=ReportText(s,"stopReason").Trim().TrimEnd('。');
            return ("已停止",(cause.Length>0?cause+"。":"已停止接管。")+
                (state=="done"?"有结算回执，请在「运行记录」核对结果，勿重复操作。":review),false);
        }
        if(state=="done"){
            return ReportText(s,"outcome") switch {
                "completed"=>("已结算","",true),
                "interrupted"=>("模拟中断","本局模拟中断。"+review,false),
                _=>("待核对","结算结果无法确认。"+review,false)
            };
        }
        if(!stopping&&state=="error"&&mode=="joint"&&MatchesRun(s,session,device,mode,version,buildId)&&
           TacticError(reason))
            return ("战术待核对",reason+"。请核对本局选牌和确认结果，勿重复提交。",false);
        if(state=="error"&&mode=="joint"&&MatchesRun(s,session,device,mode,version,buildId)&&
           PreparationError(reason) is {Length:>0} warning)
            return ("请接手",warning,false);
        return (state,reason) switch {
            ("stopped","游戏窗口已失焦或变更，已停止")=>("请接手","游戏已失焦或窗口已变更。请核对原窗口和最后一次操作，勿重复点击。"+read,false),
            ("stopped" or "error","模拟器当前前台不是官服明日方舟，已停止")=>("请接手","模拟器前台已变化。请先核对原窗口和本局画面，勿重复操作。"+read,false),
            ("error","等待开局超时，未提交匹配")=>("等待超时","助手已停止等待。请核对是否已手动匹配，勿重复匹配。",false),
            ("error","Ready round changed or unreadable")=>("请接手","未核实本回合就绪。请查看倒计时和就绪状态，勿重复点击。",false),
            ("error",_) when reason.StartsWith("Purchase confirmation did not open",StringComparison.Ordinal)=>
                ("请接手",PurchaseAdvice,false),
            _=>("请接手","接管已结束。"+review+read,false)
        };
    }

    void ClearHandoffBadge()
    {
        if(WindowState==WindowState.Minimized||handoffBadge==null)return;
        if(TaskbarItemInfo==handoffBadge)TaskbarItemInfo=null;
        handoffBadge=null;
    }

    void ShowHandoff(string label,string advice,bool supply=false)
    {
        LampState(label);
        if(advice.Length==0)return;
        Log(advice,"warn");
        if(!running){
            Brief.Text=supply?"道具补给 · "+label:label;
            Desc.Text=advice;
            Desc.ToolTip=null;
            CoreLine.Text="";
        }
        if(!running&&!preview&&!closing&&(Device=="pc"||supply)&&WindowState==WindowState.Minimized&&TaskbarItemInfo==null)
            TaskbarItemInfo=handoffBadge=new TaskbarItemInfo {
                Description=Brief.Text+" · 卫戍助手",ProgressValue=1,
                ProgressState=label=="已停止"?TaskbarItemProgressState.Paused:TaskbarItemProgressState.Error
            };
    }

    void StopUnconfirmed(string reason)
    {
        stopRequested=true;
        stopping=captureAfterSupply=false;
        Buttons();LampState("待核对");
        Brief.Text="待核对";
        Desc.Text="停止请求未确认发送，控制进程可能仍在操作。请重试停止，确认退出前勿重复操作。";
        Desc.ToolTip=null;
        CoreLine.Text="";
        Log(Desc.Text+reason,"warn");
    }

    void RenderRunDetails(JsonObject s,bool active)
    {
        if(active&&ReportFlag(s,"stopWriteUnconfirmed")){
            Brief.Text="待核对";Desc.Text=ReportText(s,"message");Desc.ToolTip=null;CoreLine.Text="";
            return;
        }
        if(active&&(stopRequested||PendingExit(s))){
            Brief.Text=stopRequested?"正在停止":"等待退出";
            Desc.Text=ReportFlag(s,"stopSent")?ReportText(s,"message"):"控制进程尚未确认退出，请勿重复操作。";
            Desc.ToolTip=null;
            CoreLine.Text="";
            return;
        }
        var plan=jointPlan;
        if(!active&&plan!=null){jointPlan=null;RefreshPlan();}
        if(Unverified(s)){
            Brief.Text="回执待核对";Desc.Text="请先核对游戏画面和运行记录。";CoreLine.Text="";
            return;
        }
        var finalStyle=Val(s,"style")==""?plan??Id(Current):Val(s,"style");
        Brief.Text=Val(ReportStyle(finalStyle),"name")+"   ·   "+(active?"运行中":"已结束");
        Desc.Text="操作回执 "+(s["actions"]??0)+"　流派改购 "+(s["biases"]??0)+"　最近推理 "+(s["inferMs"]?.ToString()??"—")+" ms";
        // The time of a receipt is not evidence that the worker is stuck.
        var last="";
        if(active&&runMode=="joint"&&ReportText(s,"state")=="running"&&ReportText(s,"message")=="正在战斗"&&
           CurrentRun(s)&&DateTimeOffset.TryParseExact(ReportText(s,"updatedAt"),new[]{"yyyy-MM-dd'T'HH:mm:ss.fffzzz","yyyy-MM-dd'T'HH:mm:sszzz"},
               System.Globalization.CultureInfo.InvariantCulture,System.Globalization.DateTimeStyles.None,out var stamp))
            last=$"上次回执 {stamp:HH:mm:ss} · 正在战斗\n若画面长时间不变，请先停止接管，确认退出后再操作。";
        CoreLine.Text=Words([last,AlphaModel.Summary(s),ReverseMetrics(s),Val(s,"squad10Summary"),Val(s,"alliance13Summary"),SessionMetrics(s),Val(s,"styleSummary"),preferReward?"免费招募改选 "+(s["rewardBiases"]??0):""],"\n");
    }

    async Task FinishRun(JsonObject status)
    {
        if(closing||!Exited(status))return;
        var notice=RecoveryNotice(status,stopping||stopRequested,runSession,runDevice,runMode,
            Program.Version,Program.BuildId(packageRoot));
        var supply=notice.Label!="待核对"&&SupplyCause(status)!="";
        if(supply&&stopRequested&&!stopping&&ReportText(status,"state")=="error"&&status["stopReason"]==null)
            notice=("待核对",notice.Advice,false);
        if(pendingSupply is {} previous&&PlainStop(status)&&CurrentRun(status)&&SameSupplyRound(status)){
            notice=("已停止",StoppedAdvice+PreviousSupply+previous.Text,false);
            supply=true;
        }
        pendingSupply=null;
        var wasRunning=running;
        bool allowSample=wasRunning&&(jointPlan!=null||ReportText(status,"start")=="attach")&&
            captureAfterSupply&&supply&&!stopping&&!stopRequested&&!preview&&!Replay&&runMode=="joint"&&
            runDevice=="adb"&&Device=="adb"&&port=="16384"&&CurrentRun(status)&&notice.Label=="请接手";
        captureAfterSupply=false;
        poll.Stop();running=stopping=awaitingJoint=false;
        var wasBusy=busy;busy=true;
        try {
            // A stale plan or broken summary must not keep the poller alive.
            if(wasRunning){
                try {RenderRunDetails(status,false);}
                catch(Exception ex){
                    if(!supply)notice=("待核对","任务已退出，界面信息未能刷新。请核对「运行记录」，勿重复操作。",false);
                    Log(ex.Message,"warn");
                }
            }
            Buttons();
            var message=ReportText(status,"message");
            if(!notice.Settle){
                if(!supply&&notice.Label!="待核对"&&ReportText(status,"state")=="error"&&message.Length>0&&
                    (runMode!="joint"||JointContext(message)==""))
                    Log("错误详情　"+message,"warn");
                ShowHandoff(notice.Label,notice.Advice,supply);
                if(allowSample)await TryHandoffSample(status);
            }
            if(closing)return;
            if(await Call("history") is not JsonArray records)throw new InvalidDataException("记录格式异常。");
            db["records"]=records;
            if(!notice.Settle||closing||running)return;
            if(stopRequested||!HistoryConfirms(records)){
                ShowHandoff("待核对","未找到唯一且一致的结算记录。请核对「运行记录」与游戏画面，勿重复操作。");
                return;
            }
            if(message.Length>0)Log(message,"ok");
            LampState(notice.Label);
            AfterSettlement();
        } catch(Exception ex){
            if(notice.Settle)ShowHandoff("待核对","未能核实本局结算记录，请手动核对。");
            Log("任务已结束，界面更新失败。请在「运行记录」打开记录目录核对。"+ex.Message,"warn");
        } finally {busy=wasBusy;Buttons();}
    }
}
