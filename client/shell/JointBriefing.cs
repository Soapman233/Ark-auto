using System.Windows;
using System.Windows.Controls;

namespace ArkAuto;

public partial class Shell
{
    string? jointPlan;
    bool awaitingJoint,captureAfterSupply,briefingStopSeen;
    bool CanWaitJoint=>Device=="adb"&&"127.0.0.1:"+port==Controller.JointToken&&!Replay&&!Guided
        &&!Flag(live,"ready")&&info["round"]==null
        &&Val(info,"mode") is ("" or "joint")&&Val(info,"modeId") is ("" or "mode_multi_funny");

    string? ConfirmJoint(bool unlock)
    {
        boardEvidence=squad10=alliance13=captureAfterSupply=false;
        var panel=new StackPanel();
        var dialog=Dialog("等待联合开局",panel,446);
        panel.Children.Add(Label("MuMu 0 号机  ·  标准模拟  ·  实验功能",16,true));
        var previous=ModelChoice(panel);
        panel.Children.Add(Label("尚未通过多人整局验收。测试中曾因连续未操作被判中断，重复发生可能禁用模拟。暂不建议公开匹配。",13,true,"Warning",10));
        panel.Children.Add(Label("1. 保持明日方舟在模拟器前台，点击下方按钮预热。",13,false,"Text",14));
        panel.Children.Add(Label("2. 等助手显示「可以匹配」后，在游戏中手动匹配标准模拟。",13,false,"Text",6));
        panel.Children.Add(Label("3. 助手从本局简报开始接管，最多一局，不会自动匹配。",13,false,"Text",6));
        panel.Children.Add(Label("首选流派",13,true,"Text",16));
        var choices=new ComboBox {Margin=new Thickness(0,6,0,0)};
        System.Windows.Automation.AutomationProperties.SetName(choices,"首选流派");
        foreach(var style in Strategy.StandardChoices(pool,styles)){
            var item=new ComboBoxItem {Content=Val(style,"name"),Tag=Val(style,"id")};
            choices.Items.Add(item);
            if(Val(style,"id")==selection)choices.SelectedItem=item;
        }
        bool unavailable=choices.SelectedItem==null&&selection!="auto";
        choices.SelectedItem??=choices.Items.OfType<ComboBoxItem>().FirstOrDefault(i=>i.Tag.ToString()==Strategy.JointDefault)
            ??choices.Items.OfType<ComboBoxItem>().FirstOrDefault();
        panel.Children.Add(choices);
        panel.Children.Add(Label(Strategy.StandardHint+(unavailable?"请核对新的首选流派。":"开局后会再核对本局盟约。"),
            12,false,unavailable?"Warning":"Muted",7));
        if(control.Squad10Ready)
            panel.Children.Add(Label("预热只使用所选基础模型。使用 squad-10 请手选杰西卡，进入标准模拟整备页后点「开始任务」。",12,false,"Accent",8));
        BoardEvidenceOption(panel);
        var sample=new CheckBox{Name="CaptureAfterSupply",Content="本局遇到道具补给时，接管退出后自动只读采样",
            Margin=new Thickness(0,12,0,0),IsChecked=false};
        panel.Children.Add(sample);
        choices.SelectionChanged+=(_,_)=>sample.IsChecked=false;
        previous.Checked+=(_,_)=>sample.IsChecked=false;
        previous.Unchecked+=(_,_)=>sample.IsChecked=false;
        panel.Children.Add(Label("仅本次，最多 45 秒、90 帧或 128 MB。完整截图可能包含昵称和弹窗，仅存本机，不上传。可点「停止采样」。请自行选道具、确认并查看装备栏，助手不会自动续局。",12,false,"Muted",5));
        panel.Children.Add(Label("第三方操作有账号风险，请随时准备手动接管。",12,false,"Warning",12));
        if(unlock)panel.Children.Add(Label("将临时解除 MuMu 的停止标记，结束后恢复。",12,false,"Warning",6));
        Actions(dialog,panel,unlock?"解除停止并预热":"开始预热",()=>choices.SelectedItem is ComboBoxItem,fixedFooter:true);
        if(dialog.ShowDialog()!=true)return null;
        alphaModel=previous.IsChecked==true?AlphaModel.Previous:AlphaModel.Default;
        captureAfterSupply=sample.IsChecked==true;
        return (choices.SelectedItem as ComboBoxItem)?.Tag.ToString();
    }

    async void WaitJointClick(object sender,RoutedEventArgs e)
    {
        if(preview||closing||running||busy||stopping||!CanWaitJoint||!Equipped)return;
        busy=true;Buttons();
        try{
            var status=await Call("status");
            if(closing)return;
            if(status is not JsonObject current||!Exited(current)){
                ShowHandoff("待核对","尚未确认上次任务已退出，请勿重复预热或匹配。");
                return;
            }
            var unlock=Flag(status?["locks"],"adb");
            var stopVersion=Val(status?["locks"],"adbVersion");
            var style=ConfirmJoint(unlock);
            if(style==null||closing||!CanWaitJoint)return;
            var result=(await Call("waitJoint",new JsonObject {
                ["device"]=Device,["token"]="127.0.0.1:"+port,["mode"]="joint",
                ["alphaModel"]=alphaModel,["alphaModelSha256"]=AlphaModel.Hash(alphaModel),
                ["style"]=style,["confirm"]=true,["unlock"]=unlock,["stopVersion"]=stopVersion,["boardEvidence"]=boardEvidence,
                ["captureAfterSupply"]=captureAfterSupply
            }))!.AsObject();
            TrackRun(result,"joint");
            briefingStopSeen=false;
            if(!running){await FinishRun(result);return;}
            live=null;info=new();target="";allowPivot=preferReward=false;
            jointPlan=style;poll.Start();
            RefreshPlan();
            if(HoldBriefing(result))return;
            if(!CanShowProgress(result)||!ReportFlag(result,"active")){
                ShowHandoff("待核对","未确认控制进程状态，请勿重复预热或匹配。");
                return;
            }
            if(!briefingStopSeen&&!PendingExit(result))
                Log("已请求 "+AlphaModel.Name(alphaModel)+"，首选 "+Val(ReportStyle(style),"name")+"。出现「可以匹配」后再手动匹配标准模拟。");
            if(captureAfterSupply)Log("本局已允许补给交接采样。请在游戏中手动完成补给和后续操作。");
            RenderJoint(result);
        }catch(Exception ex){ShowHandoff("启动中断",ex.Message+" 请先检查任务状态，勿重复启动。");}
        finally{busy=false;Buttons();}
    }

    // The worker's waiting receipt can predate the controller's stop snapshot.
    // A later clear snapshot cannot re-authorize matching for this task.
    bool HoldBriefing(JsonObject status)
    {
        if(jointPlan==null||runDevice!="adb"||!ReportFlag(status,"active"))return false;
        if(status["locks"] is not JsonObject locks||locks["adb"] is not JsonValue flag||
           !flag.TryGetValue<bool>(out var blocked)||blocked||locks["adbVersion"]!=null)
            briefingStopSeen=true;
        if(!briefingStopSeen||PendingExit(status)||stopping||stopRequested||Unverified(status)||
           status["round"]!=null&&!ReportFlag(status,"waitingBriefing"))return false;
        const string warning="检测到停止状态或无法核实。请勿匹配，确认助手退出前不要操作。";
        awaitingJoint=false;
        JointHint.Text="";
        Buttons();
        LampState("待核对");
        Brief.Text="停止状态待核对";Desc.Text=warning;Desc.ToolTip=null;CoreLine.Text="";
        if(lastReport!=warning){Log(warning,"warn");lastReport=warning;}
        return true;
    }

    // Only the worker can signal that both device and models are ready.
    bool RenderJoint(JsonObject status)
    {
        var actual=Val(status,"style");
        var style=ReportStyle(actual==""?jointPlan!:actual);
        if(Val(status,"state") is "done" or "stopped" or "error" or "interrupted" or "unknown"){
            LampState("等待退出");
            JointHint.Text="正在等待控制进程退出，请勿重复匹配。";
            JointHint.SetResourceReference(TextBlock.ForegroundProperty,"Accent");
            return true;
        }
        bool confirmed=Val(status,"modeId")=="mode_multi_funny"&&!ReportFlag(status,"waitingBriefing");
        awaitingJoint=!confirmed&&status["round"]==null&&Val(status,"state")!="done";
        bool canMatch=awaitingJoint&&!briefingStopSeen&&!stopping&&!stopRequested&&Val(status,"state")=="running"&&ReportFlag(status,"waitingBriefing");
        var selected=Plans.Items.OfType<ListBoxItem>().FirstOrDefault(i=>i.Tag.ToString()==Val(style,"id"));
        if(selected!=null&&Plans.SelectedItem!=selected){
            changing=true;
            try{Plans.SelectedItem=selected;Plans.ScrollIntoView(selected);}
            finally{changing=false;}
        }
        MatchMode.Text="联合模拟 · 标准模拟";MatchMode.ToolTip=MatchMode.Text;
        Buttons();
        if(!awaitingJoint){
            LampState("接管中",true);
            Commander.Text=Val(pool["bands"],Val(status,"commander")) is {Length:>0} name?name:"—";
            BondStatus.Text="本局简报";
            var reason=Val(status,"styleFallbackReason");
            Pacts.Text=actual!=""&&actual!=jointPlan?(reason.Length>0?reason+"，":"")+"已切换至"+Val(style,"name")+"。":"按本局可用流派接管。";
            Pacts.ToolTip=Pacts.Text;
            return false;
        }
        var phase=stopping?"正在停止":stopRequested?"待核对":canMatch?"可以匹配":Val(status,"state")=="running"?"核验中":"预热中";
        LampState(phase,canMatch);
        Commander.Text="等待简报";BondStatus.Text="等待简报";
        Pacts.Text="若主盟约被禁用，将自动切换至可用流派。";
        Pacts.ToolTip=Pacts.Text;
        Brief.Text="首选  ·  "+Val(style,"name");
        JointHint.Text=stopping?"正在停止本次等待。":canMatch?"预热完成，请手动匹配标准模拟。":
            phase=="核验中"?"正在核验本局简报。":"正在预热，请先不要匹配。";
        JointHint.SetResourceReference(TextBlock.ForegroundProperty,canMatch?"Success":"Accent");
        Desc.Text="核心　"+Words(Values(style["core"]),"、");
        CoreLine.Text=Words([AlphaModel.Summary(status),"仅接管一局，不会自动匹配。"],"\n");
        return true;
    }
}
