using Microsoft.Win32;
using System.Windows;
using System.Windows.Controls;

namespace ArkAuto;

public partial class Shell
{
    bool Guided => info["guidance"] is JsonObject;
    bool lessonActive;
    bool lessonEvidence;
    bool CanLesson => Equipped&&!Replay&&Device=="adb"&&target==Controller.JointToken&&
        "127.0.0.1:"+port==Controller.JointToken&&Controller.LessonAvailable(info);

    bool ConfirmLesson(bool unlock)
    {
        lessonEvidence=false;
        var panel=new StackPanel();
        var dialog=Dialog("辅助入门",panel,432);
        panel.Children.Add(Label("MuMu 0 号机  ·  入门协议",16,true));
        panel.Children.Add(Label("从当前引导开始，按画面翻页、选择杜遥夜、编入维什戴尔并购买拜松。",13,false,"Text",12));
        panel.Children.Add(Label("首次部署时，尝试把拜松拖到引导格并选向右。确认后只读观察最多 8 秒，随后交还操作。不会开始战斗、确认退出或进入匹配。",13,false,"Text",10));
        var save=new CheckBox{Name="LessonEvidence",IsChecked=false,Content="保存本次首次部署截图",Margin=new Thickness(0,12,0,0)};
        panel.Children.Add(save);
        panel.Children.Add(Label("仅保存在本机运行记录。最多 9 张完整训练画面，可手动删除。",12,false,"Muted",5));
        panel.Children.Add(Label("尚未实机验收。请保持游戏在前台，留意提示并随时准备接手。",13,true,"Warning",12));
        if(unlock)panel.Children.Add(Label("本次将临时解除 MuMu 停止标记，结束后恢复。",12,false,"Warning",6));
        Actions(dialog,panel,unlock?"解除停止并辅助":"开始辅助",()=>true);
        if(dialog.ShowDialog()!=true)return false;
        lessonEvidence=save.IsChecked==true;
        return true;
    }

    async Task StartLesson()
    {
        if(!CanLesson||preview||busy||running||stopping||closing)return;
        var unlock=Flag(db["locks"],"adb");
        var stopVersion=Val(db["locks"],"adbVersion");
        if(!ConfirmLesson(unlock)||closing)return;
        busy=true;Buttons();
        try {
            var status=(await Call("lesson",new JsonObject{["device"]="adb",["token"]=target,
                ["mode"]="training",["confirm"]=true,["unlock"]=unlock,["stopVersion"]=stopVersion,["lessonEvidence"]=lessonEvidence}))!.AsObject();
            running=lessonActive=Flag(status,"active");lastReport="";
            Log("入门辅助将尝试部署一次拜松，随后交还操作。");
            RenderLessonStatus(status,running);
            if(running)poll.Start();
        } catch(Exception ex){Reset();Log(ex.Message,"warn");LampState("未启动");}
        finally{busy=false;Buttons();}
    }

    static string LessonCounts(JsonNode item)=>
        $"已确认翻页 {item["pages"]??0} 次，游戏操作 {item["controls"]??0} 次";

    void RenderLessonStatus(JsonObject s,bool active)
    {
        if(s["locks"]!=null)db["locks"]=s["locks"]!.DeepClone();
        bool deploy=!active&&Val(s,"handoff")=="deployment";
        bool inspect=!active&&Val(s,"handoff")=="inspectDeployment";
        bool done=!active&&Val(s,"handoff")=="deployed"&&s["pendingLesson"]==null;
        string next=Val(s["lessonFollow"],"phase");
        bool second=done&&Val(s,"round")=="2"&&Val(s["lessonFollow"],"status")=="round2"
            &&Val(s["lessonFollow"],"round")=="2"&&next is ("refresh" or "upgrade");
        bool changed=done&&s["lessonFollow"]!=null&&!second&&Val(s,"round")!="1";
        if(!active){
            poll.Stop();lessonActive=running=stopping=false;
            target="";live=null;
            info["guidance"]=second?
                new JsonObject {["phase"]="preparation",["label"]="第 2 回合",["guide"]=next,["milestone"]="round2_"+next,
                                ["economy"]=s["lessonFollow"]?["economy"]?.DeepClone()}:
                (deploy||inspect||done)&&!changed?
                new JsonObject {["phase"]="preparation",["label"]=done?"已部署":inspect?"待核对":"手动部署",["guide"]="deploy"}:
                new JsonObject {["phase"]="manual",["label"]="请重新读取当前画面"};
            info["round"]=second?2:(deploy||inspect||done)&&!changed?1:null;
            info["message"]=Val(s,"message");
            RefreshPlan();
        }
        LampState(active?"辅助中":deploy?"请部署":inspect?"待核对":done?"请接手":"已停止",active);
        Brief.Text=active?"入门辅助":second?(next=="refresh"?"第 2 回合 · 刷新商店":"第 2 回合 · 升级"):
            changed?"后续画面待核对":deploy?"请手动部署拜松":inspect?"请核对拜松的位置和朝向":done?"拜松已部署 · 向右":"入门辅助已停止";
        Desc.Text=Val(s,"message");
        Desc.ToolTip=Desc.Text;
        CoreLine.Text=LessonCounts(s)+(s["pendingLesson"]!=null&&!active?"\n上次操作未确认，请核对游戏画面。":"");
        if(active){
            GuidePanel.Children.Clear();
            GuidePanel.Children.Add(Label("入门辅助",14,true));
            GuidePanel.Children.Add(Label("请保持游戏在前台。",13,false,"Text",12));
            GuidePanel.Children.Add(Label("尝试部署一次拜松后交还操作。",13,false,"Text",6));
            GuidePanel.Children.Add(Label("点击下方「停止辅助」可随时接手。",12,false,"Muted",12));
        }
        Buttons();
    }

    void RenderTrainingShop(JsonNode guide){
        if(guide["economy"] is not JsonObject shop || shop["slots"] is not JsonArray slots || slots.Count!=4 ||
           Val(shop,"round")!="2" || Val(shop,"modeId")!="mode_training_2" || Val(shop,"level")!="1" ||
           Val(shop,"phase")!=Val(guide,"guide") || Val(shop,"phase") is not ("refresh" or "upgrade")) return;
        var lines=new List<(string name,string price)>();
        foreach(var cell in slots){
            if(cell is not JsonObject item || item["sold"] is not JsonValue status ||
               !status.TryGetValue<bool>(out var sold)) return;
            var name=Val(item,"name");
            if(!sold && (name.Length is 0 or >12 || !int.TryParse(Val(item,"price"),out var price) || price is <1 or >6))return;
            lines.Add(sold?("已售出",""): (name, Val(item,"price")+" 金"));
        }
        GuidePanel.Children.Add(Label($"商店 Ⅰ　　资金 {Val(shop,"funds")}　·　{(Val(shop,"phase")=="refresh"?"刷新":"升级")} {Val(shop,"cost")}",12,true,"Text",12));
        foreach(var line in lines){
            var row=new DockPanel{Margin=new Thickness(0,2,0,0)};
            var price=Label(line.price,12,false,"Muted");
            DockPanel.SetDock(price,Dock.Right);
            row.Children.Add(price);
            row.Children.Add(Label(line.name,12,false,line.price.Length>0?"Text":"Muted"));
            GuidePanel.Children.Add(row);
        }
    }

    void RenderGuide(){
        GuidePanel.Children.Clear();
        GuidePanel.Visibility=Guided?Visibility.Visible:Visibility.Collapsed;
        PlanPanel.Visibility=Guided?Visibility.Collapsed:Visibility.Visible;
        AdjustBonds.Visibility=Guided?Visibility.Collapsed:Visibility.Visible;
        if(!Guided)return;
        var guide=info["guidance"]!;
        var stage=Val(guide,"phase");
        var training=Val(info,"mode")=="training";
        var terminal=stage is "exitPrompt" or "interrupted";
        var heading=Val(guide,"label");
        GuidePanel.Children.Add(Label(training&&!terminal?"入门协议":"画面状态",14,true));
        if(training&&!terminal){
            var phases=new[]{("menu","选择训练"),("briefing","确认本局信息"),("selection","选择策略"),
                             ("squad","自选编队"),("preparation","整备操作")};
            for(int i=0;i<phases.Length;i++){
                var (id,title)=phases[i];
                var current=id==stage||id=="preparation"&&stage=="training"&&info["round"]!=null;
                var text=Label($"{i+1:00}　{title}",13,current,current?"Accent":"Muted",14);
                GuidePanel.Children.Add(text);
            }
        }else GuidePanel.Children.Add(Label(heading,14,true,"Warning",12));
        GuidePanel.Children.Add(Divider(14));
        GuidePanel.Children.Add(Label(Replay?"截图复盘，不连接设备。":CanLesson?
            "确认后辅助至首次部署。":"只读当前画面，不执行操作。",12,false,"Muted"));
        if(training&&!terminal&&Val(info,"round")=="2"&&stage=="preparation")RenderTrainingShop(guide);
        SeePlan.Visibility=Visibility.Collapsed;
        BondStatus.Text="不适用";
        Pacts.Text=terminal?"已停止推荐和接管。":CanLesson?"引导指定干员，无需选择流派。":"本页不参与流派推荐。";
        Pacts.ToolTip=Pacts.Text;
        if(!training)MatchMode.Text=heading;
        MatchMode.ToolTip=MatchMode.Text;
        Brief.Text=heading;
        Desc.Text=Val(info,"message");
        Desc.ToolTip=Desc.Text;
        CoreLine.Text=CanLesson?"仅在当前训练内操作。尝试部署拜松并选向右，随后请接手。":Val(guide,"cue") switch {
            "briefing_ready"=>"「准备就绪」已高亮。核对本局信息后可手动确认。",
            "confirm_strategy"=>"当前选择为杜遥夜。核对策略后可手动确认。",
            "select_wisadel"=>"编队中还没有干员。引导框选了维什戴尔。",
            "squad_ready"=>"维什戴尔已选中。「准备就绪」已高亮。",
            "preview_bison"=>"商店高亮了拜松，费用为 2，当前有 3 点资金。",
            "review_purchase"=>"「确认购买」已高亮。费用为 2，请先核对卡面，避免重复购买。",
            _=>GuideHint(Val(guide,"guide"),terminal||Replay)
        };
        if(!terminal&&!CanLesson&&training){
            CoreLine.Text=Val(guide,"milestone") switch {
                "deploy_prompt"=>"按引导从整备区拖出拜松，确认部署方向。请手动完成。",
                "deployed_bonds"=>"画面显示「炎」「坚守」，剩余可放置 7 名。请核对场上的拜松和朝向。",
                "battle_transition"=>"第 1 回合已切到作战画面。等待下一轮整备后重新读取。",
                "round2_refresh"=>"请先检查商店里的干员。刷新会替换当前商品。",
                "round2_upgrade"=>"请按高亮提示手动升级。助手没有执行消费操作。",
                _=>CoreLine.Text
            };
        }
    }
    static string GuideHint(string kind,bool passive) => kind switch {
            "refresh"=>"刷新会替换商店里的干员和装备。先检查剩余资金。",
            "bench"=>"整备区里的干员还未上场。",
            "deploy"=>"将整备区的干员拖到引导标出的格子，再确认朝向。",
            "trait"=>"查看干员特质，核对羁绊效果和触发条件。",
            "squad"=>"先看本局可用干员，再按引导确认自选编队。",
            "selection"=>"留意左侧顺序和已被选走的策略。",
            "briefing"=>"核对本局开放的盟约、地图和敌方领袖。",
            _=>passive?"":"按游戏引导操作后，可重新读取。"
    };

    void ShowSnapshot(JsonObject data){
        beforeReplay??=selection;
        live=null;target="";selection="auto";
        info=data.DeepClone().AsObject();
        info["label"]="本地截图";info["source"]="image";info["ready"]=false;info["replay"]=true;
        Go("home");RefreshPlan();LampState("截图复盘");
        Log(Val(info,"message"));
        if(!Guided&&HasEvidence)Log("推荐 "+Val(Best?["style"],"name")+"　"+Words(Values(Best?["reasons"])),"ok");
    }

    async void ImportScreenshot(object sender,RoutedEventArgs e){
        if(preview||running||busy||closing||sender is not Button button)return;
        var dialog=new OpenFileDialog{Title="选择 16:9 游戏截图",Filter="游戏截图|*.png;*.jpg;*.jpeg",CheckFileExists=true};
        if(dialog.ShowDialog(this)!=true)return;
        busy=true;live=null;target="";Buttons();
        button.IsEnabled=false;button.Content="正在识别…";
        try{
            var data=(await Call("image",new(){["path"]=dialog.FileName}))!.AsObject();
            if(closing)return;
            if(!Flag(data,"ok"))throw new Exception(Val(data,"message"));
            ShowSnapshot(data);
        }catch(Exception ex){if(!closing)Problem(ex);}
        finally{busy=false;button.Content="导入截图";button.IsEnabled=true;Buttons();}
    }
}
