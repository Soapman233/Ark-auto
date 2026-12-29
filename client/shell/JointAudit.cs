using System.Windows;
using System.Windows.Controls;

namespace ArkAuto;

public partial class Shell
{
    static string AuditSummary(JsonObject audit)
    {
        string outcome=Val(audit,"settlement") switch {
            "completed"=>"通关","defeat"=>"正常败北","interrupted"=>"模拟中断",_=>"结算未核实"
        };
        var rounds=(audit["rounds"] as JsonArray)?.OfType<JsonObject>().ToArray()??[];
        var issues=Values(audit["flags"]).Concat(rounds.SelectMany(r=>Values(r["flags"]))).ToHashSet();
        var details=new List<string>{
            Flag(audit,"accepted")?"本局稳定性通过":"本局稳定性未通过",outcome,
            $"回合通过 {audit["acceptedRounds"]??0}/{rounds.Length}",
            $"就绪回执 {audit["readyReceipts"]??0} 次"
        };
        if(audit["minimumMarginSec"]!=null)
            details.Add($"计时 {audit["timedRounds"]} 回合，最小估算余量 {audit["minimumMarginSec"]} 秒");
        var measured=rounds.Where(r=>r["prepIntervals"]?["longestMs"] is JsonValue).ToArray();
        if(measured.Length>0){
            var slow=measured.MaxBy(r=>r["prepIntervals"]!["longestMs"]!.GetValue<long>())!;
            details.Add($"第 {slow["round"]} 回合整备记录间隔最长 {slow["prepIntervals"]!["longestMs"]} 毫秒（已测 {measured.Length}/{rounds.Length} 回合）");
        }
        if(Val(audit,"source")=="replay")details.Add("离线回放");
        if(Flag(audit,"midMatch")||issues.Contains("partialAttach"))details.Add("中途接管");
        if(Flag(audit,"operatorAssisted"))details.Add("有人工干预");
        if(issues.Contains("incompleteRounds")||issues.Contains("roundSequence"))details.Add("回合记录不完整");
        if(issues.Contains("workerExit"))details.Add("未能核实控制进程正常退出，本局不计入连续验收");
        else if(issues.Contains("notLive"))details.Add("记录包含离线或演练标记，本局不计入连续验收");
        else if(issues.Contains("workerMismatch"))details.Add("控制进程与本局决策记录不一致");
        else if(issues.Contains("noDeviceEvidence"))details.Add("缺少设备操作记录");
        if(issues.Contains("tacticChain"))details.Add("战术选择或确认的任务回执不完整或相互矛盾");
        if(issues.Contains("readySequence"))details.Add("就绪点击、二次确认或结束时间与原生任务记录不符");
        var supplyTitle=Val(audit,"device") switch {
            "adb"=>"道具补给","pc"=>"机密商店",_=>"装备选择"
        };
        if(issues.Contains("supplyChain"))details.Add(supplyTitle+"的选择、确认或到账记录未通过核验");
        else if(audit["supplyPicks"]?.GetValue<int>()>0)
            details.Add($"{supplyTitle}已核实入库 {audit["supplyHandoffs"]} 次");
        if(issues.Contains("prepCutoff"))details.Add("整备超时");
        if(issues.Overlaps(["coreProtection","protectionCount"]))details.Add("核心保护记录不一致");
        if(issues.Contains("reserveExhausted"))details.Add("就绪预留不足");
        if(issues.Contains("scanClock"))details.Add("整备读盘计时未核实");
        if(issues.Contains("facingGuard"))details.Add("朝向保护记录未核实");
        if(issues.Contains("moveProof"))details.Add("部署前后的手牌、棋位或人数未核实");
        if(issues.Contains("moveNative"))details.Add("移动手势和原生记录不一致");
        if(issues.Contains("moveReceipt"))details.Add("移动指令和回执不一致");
        if(issues.Overlaps(["shopRecovery","recoveryReason"]))details.Add("商店恢复或重试次数异常");
        if(issues.Contains("shopRecoveryNative"))details.Add("选卡操作顺序未核实");
        if(issues.Contains("shopRecoveryScan"))details.Add("选卡后持有物重读未核实");
        if(issues.Overlaps(["invalidReserve","clockMismatch","statusTiming"]))details.Add("计时记录不一致");
        if(issues.Overlaps(["earlyLayout","layoutCount"]))details.Add("提前布阵未核实");
        if(issues.Overlaps(["handGuard","handGuardCount"]))details.Add("满手牌保护未核实");
        if(issues.Overlaps(["candidateGuard","candidateCount"]))details.Add("骰子改选记录不一致");
        if(issues.Contains("commandDraft"))details.Add("待选指令未确认");
        if(issues.Contains("recoveryBoard"))details.Add("恢复后棋盘未核实");
        if(issues.Contains("statusCounts"))details.Add("就绪或重读次数不一致");
        if(issues.Overlaps(["readyUnverified","readyEvidence"]))details.Add("就绪回执未核实");
        var failed=rounds.Where(r=>Values(r["flags"]).Length>0).Select(r=>Val(r,"round")).ToArray();
        if(failed.Length>0)details.Add($"待核对第 {string.Join("、",failed)} 回合");
        return string.Join(" · ",details);
    }

    void AddJointAudit(StackPanel panel,string session)
    {
        var row=new DockPanel{Margin=new Thickness(0,5,12,0)};
        var button=new Button{Content="复核整局",Height=30,Margin=new Thickness(0,0,10,0)};
        var result=Label("根据本机记录核对就绪、操作和结算。",12,false,"Muted",5);
        button.Click+=async (_,_)=>{
            if(busy||running||closing||preview)return;
            busy=true;button.IsEnabled=false;Buttons();
            try{
                result.Text="正在复核本机记录…";
                var audit=(await Call("audit",new(){["session"]=session}))!.AsObject();
                result.Text=AuditSummary(audit);
                result.SetResourceReference(TextBlock.ForegroundProperty,Flag(audit,"accepted")?"Success":"Warning");
            }
            catch(Exception ex){
                result.Text="无法复核。"+ex.Message;
                result.SetResourceReference(TextBlock.ForegroundProperty,"Warning");
            }
            finally{busy=false;button.IsEnabled=true;Buttons();}
        };
        row.Children.Add(button);row.Children.Add(result);panel.Children.Add(row);
    }
}
