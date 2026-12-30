using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Microsoft.Win32;

namespace ArkAuto;

public partial class Shell
{
    TextBlock Label(string text,double size=13,bool bold=false,string color="Text",int top=0){
        var label=new TextBlock{Text=text,TextWrapping=TextWrapping.Wrap,FontSize=size,LineHeight=Math.Ceiling(size*1.58),
            FontWeight=bold?FontWeights.SemiBold:FontWeights.Normal,Margin=new Thickness(0,top,0,0)};
        label.SetResourceReference(TextBlock.ForegroundProperty,color);
        return label;
    }
    static StackPanel Row()=>new(){Orientation=Orientation.Horizontal};
    static ScrollViewer Scroll(UIElement content)=>new(){Content=content,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,
        HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled};
    Border Divider(int margin=12){
        var line=new Border{Height=1,Margin=new Thickness(0,margin,0,margin)};
        line.SetResourceReference(Border.BackgroundProperty,"Line");
        return line;
    }
    Button Btn(string name,Action action,string? style=null){
        var b=new Button{Content=name,HorizontalAlignment=HorizontalAlignment.Left};
        if(style!=null)b.Style=(Style)FindResource(style);
        b.Click+=(_,_)=>{try{action();}catch(Exception ex){Problem(ex);}};
        return b;
    }
    void Problem(Exception ex){if(preview)throw new InvalidOperationException("UI self-check",ex);
        MessageBox.Show(this,ex.GetBaseException().Message,"卫戍助手",MessageBoxButton.OK,MessageBoxImage.Warning);}
    async void Invoke(string action,JsonObject? p=null){
        try{await Call(action,p);}catch(Exception ex){Problem(ex);}
    }
    void Page(string title,UIElement content,Button? button=null){
        var panel=new DockPanel();
        var head=new DockPanel{Margin=new Thickness(0,0,0,14)};
        if(button!=null){DockPanel.SetDock(button,Dock.Right);head.Children.Add(button);}
        head.Children.Add(Label(title,18,true,"Text"));DockPanel.SetDock(head,Dock.Top);panel.Children.Add(head);
        panel.Children.Add(content); Other.Children.Add(panel);
    }
    Window Dialog(string title,StackPanel body,int width=410){
        var window=new Window{Owner=this,Title=title,ShowInTaskbar=false,Width=width,SizeToContent=SizeToContent.Height,
            MaxHeight=SystemParameters.WorkArea.Height-42,ResizeMode=ResizeMode.NoResize,
            FontFamily=FontFamily,FontSize=13,WindowStartupLocation=preview?WindowStartupLocation.Manual:WindowStartupLocation.CenterOwner,Background=ColorOf("Canvas"),Foreground=ColorOf("Text"),
            Resources=Resources,Content=Scroll(body)};
        if(preview){window.Left=-6000;window.Top=-6000;}
        body.Margin=new Thickness(22,16,22,19);
        return window;
    }
    void Actions(Window window,StackPanel body,string label,Func<bool> accept,bool fixedFooter=false){
        var row=Row();row.Margin=new Thickness(0,20,0,0);row.HorizontalAlignment=HorizontalAlignment.Right;
        var cancel=Btn("取消",()=>window.DialogResult=false);cancel.IsCancel=true;cancel.Height=36;
        var confirm=Btn(label,()=>{if(accept())window.DialogResult=true;},"Primary");
        confirm.Height=36;confirm.FontSize=13;confirm.Margin=new Thickness(10,0,0,0);
        row.Children.Add(cancel);row.Children.Add(confirm);
        if(!fixedFooter){body.Children.Add(row);return;}
        var scroll=(ScrollViewer)window.Content;
        window.Content=null;
        body.Margin=new Thickness(22,16,22,6);
        row.Margin=new Thickness(22,8,22,14);
        var dock=new DockPanel();
        DockPanel.SetDock(row,Dock.Bottom);
        dock.Children.Add(row);dock.Children.Add(scroll);
        window.Content=dock;
    }
    string alphaModel=AlphaModel.Default;
    static string SelectedModel(RadioButton[] models)=>(string)models.Single(item=>item.IsChecked==true).Tag;
    RadioButton[] ModelChoice(StackPanel panel){
        alphaModel=AlphaModel.Default;
        var row=new WrapPanel{Margin=new Thickness(0,12,0,0)};
        row.Children.Add(Label("AlphaArk 基础模型",13,true));
        RadioButton Add(string id){
            var version=AlphaModel.Version(id);
            var item=new RadioButton{Name="Alpha"+version.Replace(".",""),Tag=id,
                Content=version+(id==AlphaModel.Default?"（默认）":""),IsChecked=id==AlphaModel.Default,
                VerticalContentAlignment=VerticalAlignment.Center,Margin=new Thickness(12,0,0,0)};
            item.SetResourceReference(Control.ForegroundProperty,"Text");
            row.Children.Add(item);
            return item;
        }
        var models=AlphaModel.Choices.Select(Add).ToArray();
        panel.Children.Add(row);
        return models;
    }
    bool allowPivot,preferReward,boardEvidence,squad10,alliance13,reverse;
    const string ReverseTitle="自动搭阵与电表倒转（试验）";
    const string ReverseRule="先凑齐 3 名投资人和 2 名奇迹干员（含手牌）。投资人达 100 层、奇迹达 328 层后，若无 FREE 且余款充足，每回合最多花 1 金尝试启动。随后只用 FREE，每回合最多免费刷新 40 次。";
    CheckBox SquadOption(StackPanel panel,ComboBox choices,Func<string> selected,RadioButton[] models)
    {
        var opt=new CheckBox{Name="Squad10",Content="本局启用 squad-10 经济决策（试验）",
            Margin=new Thickness(0,13,0,0)};
        var note=Label("",12,false,"Muted",5);
        panel.Children.Add(opt);
        panel.Children.Add(note);
        bool wanted=true;
        void Show(){
            var issue=control.Squad10Issue(selected(),live);
            opt.IsEnabled=issue.Length==0;
            opt.IsChecked=opt.IsEnabled&&wanted;
            var name=AlphaModel.Name(SelectedModel(models));
            note.Text=!opt.IsEnabled||!wanted?issue+"本局由 "+name+" 决策。":
                "首次出现不同的经济选择时评分。其余决策由 "+name+" 负责。该组合尚未通过实机验收。";
        }
        opt.Click+=(_,_)=>{wanted=opt.IsChecked==true;Show();};
        choices.SelectionChanged+=(_,_)=>Show();
        foreach(var item in models)item.Checked+=(_,_)=>Show();
        Show();
        return opt;
    }
    void BoardEvidenceOption(StackPanel panel){
        var opt=new CheckBox{Name="BoardEvidence",Content="保存本局棋位小图",Margin=new Thickness(0,14,0,0)};
        opt.Checked+=(_,_)=>boardEvidence=true;
        opt.Unchecked+=(_,_)=>boardEvidence=false;
        panel.Children.Add(opt);
        panel.Children.Add(Label("用于复核干员和朝向。仅保存到本地运行记录，最多 384 张、8 MiB，可手动删除。",12,false,"Muted",5));
    }
    string? Confirm(bool unlock){
        captureAfterSupply=allowPivot=preferReward=boardEvidence=squad10=alliance13=reverse=false;
        var observed=live;
        bool CanOfferSample(){
            if(closing||!Equipped||Replay||Guided||Device!="adb"||target!=Controller.JointToken||
               port!="16384"||observed==null||!ReferenceEquals(observed,live)||
               observed["locks"] is not JsonObject locks||db["locks"] is not JsonObject shown||
               locks["adb"] is not JsonValue flag||!flag.TryGetValue<bool>(out var stopped)||stopped!=unlock||
               !locks.ContainsKey("adbVersion")||!shown.ContainsKey("adbVersion")||
               !JsonNode.DeepEquals(locks["adb"],shown["adb"])||
               !JsonNode.DeepEquals(locks["adbVersion"],shown["adbVersion"]))return false;
            if(stopped?string.IsNullOrWhiteSpace(ReportText(locks,"adbVersion")):locks["adbVersion"]!=null)return false;
            foreach(var key in new[]{"modeId","stageId","commander","round"})
                if(!JsonNode.DeepEquals(info[key],observed[key]))return false;
            return control.CanOfferCapture(observed);
        }
        var panel=new StackPanel();var dialog=Dialog("确认单局接管",panel,448);
        panel.Children.Add(Label($"{DeviceText}  ·  {Strategy.ModeName(info)}  ·  第 {info["round"]} 回合",16,true));
        var models=ModelChoice(panel);
        panel.Children.Add(Label("本局流派",13,false,"Muted",14));
        var choices=new ComboBox{Margin=new Thickness(0,5,0,0)};
        var why=Label("",13,false,"Success",8);
        string? result=null;
        foreach(var item in ranking.OfType<JsonObject>().Where(Allowed)){
            var opt=new ComboBoxItem{Content=Val(item["style"],"name"),Tag=item};
            choices.Items.Add(opt);if(Id(item)==Id(Current))choices.SelectedItem=opt;
        }
        void Select(){
            var option=(JsonObject)((ComboBoxItem)choices.SelectedItem).Tag;
            result=Id(option);
            why.Text=Words(Values(option["reasons"]).Concat(Values(option["notes"])));
            if(why.Text=="")why.Text=Val(option["style"],"summary");
        }
        choices.SelectionChanged+=(_,_)=>Select();Select();
        panel.Children.Add(choices);panel.Children.Add(why);
        CheckBox? model=null,flip=null,sample=null;
        if(Val(live,"mode")=="solo"){
            var free=new CheckBox{Name="PreferReward",Content="免费招募时优先选流派核心（试验）",Margin=new Thickness(0,12,0,0),
                ToolTip="仅影响独立模拟的免费干员选择，保留原有验证和回执。不会额外花费资金。"};
            free.Checked+=(_,_)=>preferReward=true;
            free.Unchecked+=(_,_)=>preferReward=false;
            panel.Children.Add(free);
            var adapt=new CheckBox{Name="AllowPivot",Content="允许按来牌调整一次购卡流派（试验）",Margin=new Thickness(0,12,0,0),
                ToolTip="连续两回合持有新流派的至少两名核心且有层数基础时调整。不会强制卖牌。"};
            adapt.Checked+=(_,_)=>allowPivot=true;
            adapt.Unchecked+=(_,_)=>allowPivot=false;
            panel.Children.Add(adapt);
            if(!Replay&&!Guided&&Controller.ReverseAvailable(live)){
                var toggle=new CheckBox{Name="Reverse",Content=ReverseTitle,IsChecked=false,
                    Margin=new Thickness(0,14,0,0),ToolTip="只对本局生效。开启后会取消上方两项试验。"};
                flip=toggle;
                var note=Label("仅限本局。保留所选战斗流派，开启后会取消上方两项。",12,false,"Muted",5);
                void Switch(bool use){
                    if(use)free.IsChecked=adapt.IsChecked=false;
                    free.IsEnabled=adapt.IsEnabled=!use;
                    note.Text=use?ReverseRule+"\n只卖本轮为倒转买入的单卡，核对异常即停。收益不保底。":
                        "仅限本局。保留所选战斗流派，开启后会取消上方两项。";
                }
                toggle.Checked+=(_,_)=>Switch(true);
                toggle.Unchecked+=(_,_)=>Switch(false);
                panel.Children.Add(toggle);panel.Children.Add(note);
            }
        }else if(Val(live,"mode")=="joint"){
            if(Val(live,"modeId")=="mode_multi_funny")
                panel.Children.Add(Label(Strategy.StandardHint,12,false,"Muted",7));
            if(control.AllianceAvailable(live)){
                model=new CheckBox{Name="Alliance13",Content="记录本局流派建议（13 流派试评）",
                    IsChecked=true,Margin=new Thickness(0,13,0,0)};
                panel.Children.Add(model);
                panel.Children.Add(Label("终极模拟 · 复奏。第 2 回合起记录首次不同的经济选择，查看运行记录可见评分。实际操作仍由 AlphaArk 负责。",12,false,"Muted",5));
            }else model=SquadOption(panel,choices,()=>result??"",models);
            BoardEvidenceOption(panel);
            if(CanOfferSample()){
                var capture=new CheckBox{Name="CaptureAfterSupply",IsChecked=false,Margin=new Thickness(0,10,0,0),
                    Content="仅本局补给交接后自动只读采样"};
                sample=capture;
                panel.Children.Add(capture);
                panel.Children.Add(Label("当前仅第 3、9 轮可能出现补给。退出接管后最多采样 45 秒、90 张或 128 MB。截图可能含昵称和弹窗，仅存本机。可随时停止，不会自动续局。",12,false,"Muted",4));
                choices.SelectionChanged+=(_,_)=>capture.IsChecked=false;
                foreach(var item in models)item.Checked+=(_,_)=>capture.IsChecked=false;
            }
        }
        panel.Children.Add(Label(Device=="pc"?"授权后请在 10 秒内切回游戏。接管期间占用鼠标，切出游戏会停止。":
            "请保持明日方舟官服在模拟器前台。可随时停止，助手不会放弃本局。",13,false,"Text",12));
        panel.Children.Add(Label(Val(info,"mode")=="joint"
            ?"联合模拟仍在测试，曾因多回合无操作被判中断。重复发生可能禁用模拟，暂不建议公开匹配。"
            :"模型将自动整备和就绪。流派影响同价购卡选择。第三方操作有账号风险。",12,false,"Warning",10));
        if(unlock)panel.Children.Add(Label("将临时解除此设备的停止标记，结束后恢复。",12,false,"Warning",6));
        Actions(dialog,panel,unlock?"解除停止并接管":"接管本局",()=>result!=null,fixedFooter:true);
        if(dialog.ShowDialog()!=true)return null;
        if(sample is {IsChecked:true,IsEnabled:true}){
            if(!CanOfferSample()){
                live=null;
                Log("本局信息已变化或过期，未启动接管和采样。请重新读取本局。","warn");
                return null;
            }
            captureAfterSupply=true;
        }
        alphaModel=SelectedModel(models);
        reverse=flip is {IsEnabled:true,IsChecked:true};
        squad10=model is {Name:"Squad10",IsEnabled:true,IsChecked:true};
        alliance13=model is {Name:"Alliance13",IsEnabled:true,IsChecked:true};
        return result;
    }
    void EditBonds(object sender,RoutedEventArgs e){
        if(Guided)return;
        var body=new StackPanel();var dlg=Dialog("调整本局盟约",body,580);
        body.Children.Add(Label("单击切换状态　未标记 → 禁用 → 可借用",15,true));
        body.Children.Add(Label("借用仅影响推荐。灰色项目为模式限制，不能修改。",12,false,"Muted",4));
        var banned=Values(info["disabled"]).ToHashSet();var borrowed=Values(info["borrowed"]).ToHashSet();
        var core=Values(pool["core"]).ToHashSet();var inactive=Values(info["static"]).Concat(Values(pool["modes"]?[Val(info,"modeId")])).ToHashSet();
        foreach(bool main in new[]{true,false}){
            body.Children.Add(Label(main?"核心盟约":"附属盟约",14,true,"Text",14));
            var wrap=new WrapPanel();body.Children.Add(wrap);
            foreach(var (k,name) in pool["bonds"]!.AsObject().Where(v=>core.Contains(v.Key)==main)){
                var pick=new Button{Width=98,Margin=new Thickness(0,6,6,0),Padding=new Thickness(2,6,2,6),IsEnabled=!inactive.Contains(k)};
                void Paint(){
                    pick.Content=(!pick.IsEnabled?"限 ":banned.Contains(k)?"禁 ":borrowed.Contains(k)?"借 ":"")+name;
                    pick.Background=ColorOf(banned.Contains(k)?"Banned":borrowed.Contains(k)?"Loan":"Panel");
                    pick.Foreground=ColorOf(banned.Contains(k)?"Warning":borrowed.Contains(k)?"Success":"Text");
                }
                Paint();pick.Click+=(_,_)=>{if(banned.Remove(k))borrowed.Add(k);else if(!borrowed.Remove(k))banned.Add(k);Paint();};
                wrap.Children.Add(pick);
            }
        }
        var known=new CheckBox{IsChecked=Flag(info,"known"),Content="已核对完整禁用列表",Margin=new Thickness(0,18,0,0)};
        body.Children.Add(known);
        Actions(dlg,body,"应用",()=>{
            info["disabled"]=new JsonArray(banned.Select(s=>(JsonNode?)s).ToArray());
            info["borrowed"]=new JsonArray(borrowed.Select(s=>(JsonNode?)s).ToArray());
            info["known"]=known.IsChecked==true;info["corrected"]=true;
            info["source"]??="manual";
            RefreshPlan();Log("已按手动调整的本局盟约更新推荐。");return true;
        });
        dlg.ShowDialog();
    }
    bool Saved(string id)=>db["candidates"]!.AsArray().Any(x=>Val(x,"id")==id);
    async Task Toggle(string id){
        db["candidates"]=await Call("candidate",new(){["style"]=id,["add"]=!Saved(id)});
    }
    Button Star(string id){
        var star=new Button{Height=34,VerticalAlignment=VerticalAlignment.Center,Content=Saved(id)?"移出训练计划":"加入训练计划",HorizontalAlignment=HorizontalAlignment.Left};
        star.Click+=async (_,_)=>{
            try{await Toggle(id);star.Content=Saved(id)?"移出训练计划":"加入训练计划";if(page=="training")Go(page);}
            catch(Exception ex){Problem(ex);}
        };return star;
    }
    string LivePolicy=>control.Squad10Ready?"每局默认 AlphaArk 0.4.0，可选 0.3.2 或 0.3.0。标准莱塔尼亚、险境四合院可在接管前勾选 squad-10。"+
        (control.AllianceReady?"终极模拟选复奏，可记录 13 个流派的经济建议，不改动作。":""):
        Equipped?"每局默认 AlphaArk 0.4.0，可选 0.3.2 或 0.3.0，按流派调整同价购卡偏好。":
        "尚未连接引擎。实机默认使用 AlphaArk 0.4.0 和同价购卡偏好。";
    void CandidateResult(StackPanel host,JsonNode style,bool detail){
        var study=Val(style,"status")!="rules";
        var stats=study?null:coverage.GetValueOrDefault(Val(style,"id"));
        var heading=new WrapPanel();
        heading.Children.Add(Label(detail?"单人 N20 离线候选":Val(style,"name"),detail?13:14,true));
        var status=Label(stats?.Status??(study?"仅供研究":"暂无验收数据"),12,false,
            stats==null?"Muted":stats.Pass?"Success":"Warning");
        status.Margin=new Thickness(12,1,0,0);
        heading.Children.Add(status);
        host.Children.Add(heading);
        if(stats!=null){
            var metrics=Label(stats.Summary,12,false,"Text",3);
            metrics.ToolTip=$"离线批次 {stats.Batch} · 共 {stats.N} 局。双通指主线和隐藏战均通关，成型按终局统计。";
            host.Children.Add(metrics);
        }
        if(detail){
            var item=control.AllianceRows.OfType<JsonObject>().FirstOrDefault(row=>Val(row,"id")==Val(style,"id"));
            if(item!=null){
                string Pair(string id)=>Val(item["base"],id)+" → "+Val(item["model"],id);
                host.Children.Add(Label($"终极模拟 · 复奏　{item["n"]} 局离线对照",13,true,"Text",9));
                host.Children.Add(Label($"主线 {Pair("win")}　隐藏战 {Pair("hidden")}　成型通关 {Pair("formedWin")}",12,false,"Text",3));
                var note=Label($"左为原策略，右为试评策略。训练 {item["training"]} 对，验证时建议改选 {item["accepted"]} 次。",12,false,"Muted",3);
                note.ToolTip="四席本地模拟，每局最多改一次经济动作。只评估经济选择，未模拟识别和点击。";
                host.Children.Add(note);
                if(item["lostWins"]?.GetValue<int>()>0)
                    host.Children.Add(Label($"试评策略有 {item["lostWins"]} 局由通关变为失败，暂不自动改选。",12,false,"Warning",3));
                host.Children.Add(Label("成型条件　"+Val(item,"condition"),12,false,"Text",4));
                if(Val(style,"commander") is "band_bond" or "band_limit" or "band_iberia")
                    host.Children.Add(Label("推荐指挥官还缺少实机头像样本。试评使用复奏。",12,false,"Warning",4));
            }
            host.Children.Add(Label(LivePolicy,12,false,"Muted",5));
        }
    }
    void ReverseDetails(StackPanel details){
        details.Children.Add(Label("独立模拟 N10–N20　·　MuMu / PC　·　单局试验",13,false,"Success",4));
        details.Children.Add(Label("保留所选战斗流派，在整备时优先凑齐倒转阵容。",13,false,"Text",9));
        var buttons=Row();buttons.Margin=new Thickness(0,13,0,0);
        var home=Btn("前往一键接管",()=>Go("home"),"Primary");
        home.Name="ReverseHome";home.Height=34;home.FontSize=13;home.Margin=new Thickness(0,0,10,0);
        buttons.Children.Add(home);buttons.Children.Add(Star("meter"));details.Children.Add(buttons);
        details.Children.Add(Label("在整备页读取本局，选好战斗流派，点「开始任务」，再勾选「"+ReverseTitle+"」。每局默认关闭。",12,false,"Muted",8));
        details.Children.Add(Divider(11));
        details.Children.Add(Label("何时开始倒转",14,true));
        details.Children.Add(Label(ReverseRule,13,false,"Text",5));
        details.Children.Add(Label("5 本　用诗怀雅产币。普通回合至少留 3 金、3 个空手牌位。",13,false,"Text",6));
        details.Children.Add(Label("6 本　禁炎时可走逻各斯与 2 名远见干员的路线。",13,false,"Text",5));
        details.Children.Add(Label("只卖本轮为倒转买入的单卡，保留原有干员。核对异常会停止。可在「运行记录」查看已核实的买卖次数。",12,false,"Muted",9));
        details.Children.Add(Label("尚未通过实机验收。收益取决于来牌和盟约，不保证达到 99 金。",12,false,"Warning",7));
    }
    void Library(){
        // Source checkouts without a pool show the authored order, never a ranking.
        var rows=CatalogOnly
            ?styles.OfType<JsonObject>().Select(s=>new JsonObject {["style"]=s.DeepClone()}).ToArray()
            :ranking.OfType<JsonObject>().ToArray();
        var split=new Grid();
        split.ColumnDefinitions.Add(new(){Width=new GridLength(216)});split.ColumnDefinitions.Add(new());
        var side=new DockPanel{Margin=new Thickness(0,0,18,0)};
        var query=new TextBox{ToolTip="搜索流派、干员或别名",Height=34};
        var search=new Grid{Margin=new Thickness(0,0,0,10)};
        var hint=Label("搜索流派、干员或别名",12,false,"Muted");hint.Margin=new Thickness(11,0,0,0);hint.IsHitTestVisible=false;
        search.Children.Add(query);search.Children.Add(hint);DockPanel.SetDock(search,Dock.Top);side.Children.Add(search);
        var list=new ListBox{BorderThickness=new Thickness(0),HorizontalContentAlignment=HorizontalAlignment.Stretch};
        ScrollViewer.SetHorizontalScrollBarVisibility(list,ScrollBarVisibility.Disabled);
        side.Children.Add(list);split.Children.Add(side);
        var details=new StackPanel{Margin=new Thickness(4,0,14,0)};
        var right=Scroll(details);Grid.SetColumn(right,1);split.Children.Add(right);
        void ShowItem(){
            details.Children.Clear();right.ScrollToHome();
            if(list.SelectedItem is not ListBoxItem li){details.Children.Add(Label("未找到匹配流派。"));return;}
            var r=(JsonObject)li.Tag;var s=r["style"]!;string id=Id(r);
            details.Children.Add(Label(Val(s,"name"),19,true));
            if(id=="meter"&&!CatalogOnly)ReverseDetails(details);
            else{
            details.Children.Add(Label(Words([Val(s,"category"),Val(pool["bands"],Val(s,"commander")),
                Val(pool["bonds"],Val(s,"main")),Val(s,"status")=="study"?"仅供研究":CatalogOnly?"":"同价购卡偏好"]),13,false,"Success",4));
            details.Children.Add(Label(Val(s,"summary"),13,false,"Text",9));
            details.Children.Add(Label("核心　"+Words(Values(s["core"]),"、"),13,true,"Text",8));
            details.Children.Add(Label("替补　"+Words(Values(s["flex"]),"、"),13,false,"Muted",5));
            if(!CatalogOnly){
            var buttons=Row();buttons.Margin=new Thickness(0,14,0,0);
            var use=Btn("选用此流派",()=>{selection=id;Save();Go("home");RefreshPlan();},"Primary");
            use.IsEnabled=Allowed(r);use.FontSize=13;use.Height=34;use.Margin=new Thickness(0,0,10,0);
            buttons.Children.Add(use);buttons.Children.Add(Star(id));details.Children.Add(buttons);
            var reason=Words([Val(r,"blocked"),Words(Values(r["reasons"])),Words(Values(r["notes"]))]);
            if(reason!="")details.Children.Add(Label(reason,12,false,"Warning",8));
            details.Children.Add(Divider(9));
            CandidateResult(details,s,true);
            }
            details.Children.Add(Divider(9));
            var steps=Values(s["steps"]);
            for(int j=0;j<steps.Length;j++)details.Children.Add(Label(new[]{"开局","中期","关底"}[j]+"　"+steps[j],13,false,"Text",5));
            details.Children.Add(Label("转阵　"+Val(s,"pivot"),13,false,"Text",5));
            details.Children.Add(Label(Val(s,"risk"),12,false,"Warning",9));
            }
            details.Children.Add(Label("攻略来源",13,true,"Text",12));
            foreach(var src in s["sources"]!.AsArray()){
                var link=Btn(Val(src,"title")+" ↗",()=>Invoke("source",new(){["url"]=Val(src,"url")}),"Link");
                link.Padding=new Thickness(0,4,6,4);details.Children.Add(link);
            }
        }
        void Filter(){
            list.Items.Clear();var q=query.Text.Trim();hint.Visibility=q==""?Visibility.Visible:Visibility.Hidden;
            foreach(var r in rows){
                var s=r["style"]!;
                var text=Words([Val(s,"name"),Words(Values(s["aliases"])),Words(Values(s["core"])),Words(Values(s["flex"])),Val(pool["bands"],Val(s,"commander")),Val(pool["bonds"],Val(s,"main"))]);
                if(!text.Contains(q,StringComparison.OrdinalIgnoreCase))continue;
                var l=new ListBoxItem{Content=Val(s,"name")+(Id(r)=="meter"?"　单人试验":Val(s,"status")=="study"?"　研究":!CatalogOnly&&!Allowed(r)?"　受限":""),Tag=r,Padding=new Thickness(9,8,4,8)};
                list.Items.Add(l);if(Id(r)==Id(Current))list.SelectedItem=l;
            }
            if(list.SelectedIndex==-1&&list.Items.Count>0)list.SelectedIndex=0;
            if(list.SelectedItem!=null)list.ScrollIntoView(list.SelectedItem);ShowItem();
        }
        list.SelectionChanged+=(_,_)=>ShowItem();query.TextChanged+=(_,_)=>Filter();Filter();
        Page($"流派库　{styles.Count}",split);
    }
    void Training(){
        var list=new StackPanel();
        list.Children.Add(Label("单人 N20 离线验收　双通要求主线和隐藏战均通关，成型按终局统计。",13));
        list.Children.Add(Label(LivePolicy+"加入计划不会自动训练或替换模型。",12,false,"Muted",3));
        AddModelCheck(list);
        foreach(var s in styles.OfType<JsonObject>().OrderByDescending(s=>Saved(Val(s,"id")))){
            var id=Val(s,"id");list.Children.Add(Divider(9));
            var line=new DockPanel();var btn=Star(id);btn.Margin=new Thickness(14,0,14,0);DockPanel.SetDock(btn,Dock.Right);line.Children.Add(btn);
            var title=new StackPanel();CandidateResult(title,s,false);
            title.Children.Add(Label(Val(s,"target"),12,false,"Muted",3));line.Children.Add(title);list.Children.Add(line);
        }
        Page("训练候选　"+db["candidates"]!.AsArray().Count,Scroll(list),Btn("打开保存目录",()=>Invoke("folder"),"Link"));
    }
    void LoadReplay(int index){
        if(busy||running)return;
        beforeReplay??=selection;
        live=null;target="";selection="auto";info=db["examples"]![index]!.DeepClone().AsObject();info["replay"]=true;
        Go("home");RefreshPlan();LampState("历史回放");
        Log($"回放 {info["label"]} 第 {info["round"]} 回合，未连接设备。");
        Log("推荐 "+Val(Best?["style"],"name")+"　"+Words(Values(Best?["reasons"])),"ok");
    }
    static string HistoryNotice(JsonNode? row){
        if(row is not JsonObject record||Unverified(record))
            return "无法核实这条回执，请核对原窗口与本局记录。";
        var message=ReportText(record,"message");
        var state=ReportText(record,"state");
        var reason=ReportText(record,"stopReason").Trim();
        // A countdown in a previous run is never a live instruction.
        var prefix="";
        if(SupplyText(message)||SupplyText(reason)){
            if(SupplyCause(record)==""||string.IsNullOrWhiteSpace(ReportText(record,"session"))||
               record["active"]!=null&&!Exited(record))
                return "历史补给回执待核对，请查看该局记录。";
            prefix="历史提示 · 当时已停止接管\n";
        }
        if(prefix.Length==0&&ReportText(record,"mode")=="joint"){
            if(state=="unknown")return "未收到结束回执。请核对本局记录，勿按旧提示操作。";
            if(state is ("error" or "stopped")&&JointInterruption(record) is {Length:>0} readyNotice){
                if(record["active"]!=null&&!Exited(record)||ReportFlag(record,"exitUnconfirmed"))
                    return "历史就绪记录待核对，勿按旧提示操作。";
                var stopped=state=="stopped"||record["stopReason"]!=null?StopDetails(record)+"\n":"";
                if(state=="stopped"&&message.Length>0&&!RequestedStop(message)&&JointContext(message)=="")
                    stopped+=message+"\n";
                return "历史就绪记录 · "+stopped+readyNotice;
            }
            if(PlainStop(record))return StopDetails(record);
            if(state=="error"&&record["stopReason"]==null&&PreparationError(message) is {Length:>0} warning)
                return warning;
        }
        if(state!="done"&&prefix.Length==0)return message;
        if(state=="done"&&ReportText(record,"outcome") is not ("completed" or "interrupted" or "unknown"))
            message="结算结果待核对，请查看本局记录。";
        if(record["stopReason"]==null)return prefix+message;
        if(reason.Length==0)reason="停止原因不明，请核对本局";
        if(message.Contains(reason,StringComparison.Ordinal))return prefix+message;
        return prefix+(message.Length==0?reason:reason+"\n"+message);
    }
    void Records(){
        var panel=new StackPanel();
        panel.Children.Add(Label("历史回放",15,true));
        var row=new WrapPanel {Margin=new Thickness(0,10,0,0)};
        foreach(var (ex,n) in db["examples"]!.AsArray().Select((x,n)=>(x,n))){
            var button=Btn(ex!["label"]+" · 第 "+ex["round"]+" 回合",()=>LoadReplay(n));
            button.Margin=new Thickness(0,0,10,0);row.Children.Add(button);
        }
        if(Equipped){
            var local=new Button{Content="导入截图",ToolTip="用本地引擎分析 16:9 的 PNG 或 JPG 图片，不连接设备"};
            local.Click+=ImportScreenshot;
            row.Children.Add(local);
            AddSampleButton(row);
        }
        panel.Children.Add(row);panel.Children.Add(Divider(18));panel.Children.Add(Label("近期接管",15,true));
        if(db["records"]!.AsArray().Count==0)panel.Children.Add(Label("还没有通过桌面助手启动的单局记录。",13,false,"Muted",10));
        foreach(var r in db["records"]!.AsArray()){
            if(Val(r,"mode")=="training"){
                panel.Children.Add(Label(Words([Val(r,"session"),"MuMu","入门协议",Val(r,"clientVersion")]),13,true,"Text",16));
                panel.Children.Add(Label(LessonCounts(r!),13,false,"Muted",4));
                if(r!["lessonEvidence"] is JsonObject snapshots)
                    panel.Children.Add(Label($"部署截图已保存 {snapshots["saved"]??0} 张"+
                        (Val(snapshots,"state")=="saved"?"　见本局 lesson-evidence 目录":"　未完整记录"),12,false,"Muted",4));
                panel.Children.Add(Label(Val(r,"message"),12,false,Val(r,"handoff")=="deployment"?"Text":"Warning",4));
                if(r!["pendingLesson"]!=null)panel.Children.Add(Label("上次操作未获画面确认，请先手动检查。",12,false,"Warning",4));
                panel.Children.Add(Divider(12));
                continue;
            }
            panel.Children.Add(Label(Words([Val(r,"session"),Val(r,"device")=="pc"?"PC":"MuMu",Val(r,"mode")=="solo"?"独立":"联合",
                Val(styles.FirstOrDefault(s=>Val(s,"id")==Val(r,"style")),"name")]),13,true,"Text",16));
              if(Val(r,"start")=="jointBriefing"){
                  var requested=Val(r,"requestedStyle");
                  var detail=requested!=""&&requested!=Val(r,"style")
                      ?"　首选 "+Val(styles.FirstOrDefault(s=>Val(s,"id")==requested),"name")+"，已切换流派":"";
                  panel.Children.Add(Label("等待联合开局 · 标准模拟"+detail,12,false,"Muted",4));
              }
            panel.Children.Add(Label($"操作回执 {r!["actions"]??0}　流派改购 {r["biases"]??0}　最近推理 {r["inferMs"]?.ToString()??"—"} ms",13,false,"Muted",4));
            if(r["clientVersion"]!=null)panel.Children.Add(Label(Words([Val(r,"clientVersion"),Val(r,"buildId")]),12,false,"Muted",3));
            if(AlphaModel.Summary(r) is {Length:>0} basis)panel.Children.Add(Label(basis,13,false,"Text",4));
            if(SessionMetrics(r) is { Length: >0 } metrics)panel.Children.Add(Label(metrics,12,false,"Muted",4));
            if(ReverseMetrics(r) is {Length:>0} trading)panel.Children.Add(Label(trading,13,false,"Text",4));
            if(r["mode"]?.ToString()=="joint"&&r["readyRounds"]!=null)
                panel.Children.Add(Label($"预留时间转就绪 {r["earlyReady"]??0} 次　核心保护 {r["protected"]??0} 次",12,false,"Muted",4));
            if(r["mode"]?.ToString()=="joint"&&r["earlyLayout"]!=null)
                panel.Children.Add(Label($"提前结束购物并就绪 {r["earlyLayout"]} 次　其中完成短布阵 {r["shortLayouts"]??0} 次",12,false,"Muted",4));
            if(r["mode"]?.ToString()=="joint"&&r["handGuardReady"]!=null)
                panel.Children.Add(Label($"满手牌保护后确认就绪 {r["handGuardReady"]} 次，已计入预留时间转就绪",12,false,"Muted",4));
            if(r["mode"]?.ToString()=="joint"&&r["candidateChanges"]!=null)
                panel.Children.Add(Label($"避开投机骰子 {r["candidateChanges"]} 次　连锁奖励加时预留 {r["mergeWindows"]??0} 次",12,false,"Muted",4));
            if(r["mode"]?.ToString()=="joint"){
                if(r["prepClockChecks"] is JsonObject clocks)
                    panel.Children.Add(Label($"选牌后核时 {clocks["draft"]??0} 次　商店核时 {clocks["shop"]??0} 次　缩短时限 {clocks["shortened"]??0} 次",12,false,"Muted",4));
                if(Val(r,"alliance13Summary") is {Length:>0} preview)
                    panel.Children.Add(Label(preview,13,false,"Text",4));
                else if(Flag(r,"alliance13Requested"))
                    panel.Children.Add(Label("已开启流派试评，尚无评分记录。",12,false,"Muted",4));
                if(Val(r,"squad10Summary") is {Length:>0} summary)
                    panel.Children.Add(Label(summary,13,false,"Text",4));
                else if(Flag(r,"squad10Requested"))
                    panel.Children.Add(Label("已请求 squad-10，尚无评分记录。",12,false,"Muted",4));
                if(r["openingMoves"]!=null)
                    panel.Children.Add(Label($"时间不足时优先部署首名干员 {r["openingMoves"]} 次",12,false,"Muted",4));
                if(r["shopInterruptions"]!=null)
                    panel.Children.Add(Label($"选卡未确认 {r["shopInterruptions"]} 次　完整重读 {r["shopReconciled"]??0} 次。重读不代表已扣款或到账。",12,false,"Muted",4));
                if(r["verifiedDeployments"]!=null || r["unverifiedDeployments"]!=null)
                    panel.Children.Add(Label($"本局空位部署核实 {r["verifiedDeployments"]??0} 次　未核实 {r["unverifiedDeployments"]??0} 次。换人结果请另核对。",12,false,r["unverifiedDeployments"]==null?"Muted":"Warning",4));
                if(r["keptRosterReady"]!=null)
                    panel.Children.Add(Label($"未拖动手牌，核对人数后按当时在场阵容就绪 {r["keptRosterReady"]} 次",12,false,"Warning",4));
                if(r["facingConflicts"]!=null)
                    panel.Children.Add(Label($"朝向变化 {r["facingConflicts"]} 次　跳过移动或调阵 {r["facingBlocked"]??0} 次",12,false,"Warning",4));
                if(r["readTiming"] is JsonObject timing)
                    panel.Children.Add(Label($"逐格复核完成 {timing["completed"]}/{timing["attempts"]} 次　识别与等待重叠 {timing["overlapMs"]} 毫秒",12,false,"Muted",4));
                if(r["boardEvidence"] is JsonObject evidence)
                    panel.Children.Add(Label(Flag(evidence,"enabled")
                        ?$"棋位小图已保存 {evidence["tiles"]} 张　未保存 {evidence["dropped"]} 张　见本局 board-evidence 目录"
                        :"本局未启用棋位图记录",12,false,"Muted",4));
            }
            if(Val(r,"readyEvidence")=="same-round-v1"){
                var minimum = Val(r,"minReadyMarginSec") is {Length:>0} value ? value+" 秒" : "暂无数据";
                panel.Children.Add(Label($"就绪未确认 {r["unverifiedReady"]??0} 次　计时 {r["timedReady"]??0} 次　估算最小余量 {minimum}",12,false,
                    r["unverifiedReady"]!=null?"Warning":"Muted",4));
            }
            if(r["styleSummary"]!=null)panel.Children.Add(Label(Val(r,"styleSummary"),13,false,"Text",4));
            if(r["rewardBiases"]!=null)panel.Children.Add(Label($"免费招募改选 {r["rewardBiases"]}　异常重读 {r["recoveries"]??0}",12,false,"Muted",4));
            if(r["pivot"] is JsonObject turn)panel.Children.Add(Label($"第 {turn["round"]} 回合转为 {Val(styles.FirstOrDefault(s=>Val(s,"id")==Val(turn,"target")),"name")}　已有 {Words(Values(turn["held"]),"、")}"));
            bool warn=Unverified(r)||r["stopReason"]!=null||Val(r,"state") is "error" or "stopped";
            panel.Children.Add(Label(HistoryNotice(r),13,false,warn?"Warning":"Muted",4));
            if(Equipped&&Val(r,"mode")=="joint")AddJointAudit(panel,Val(r,"session"));
            panel.Children.Add(Divider(8));
        }
        Page("运行记录",Scroll(panel),Btn("打开记录目录",()=>Invoke("folder"),"Link"));
    }
    readonly string? originalMaa=Environment.GetEnvironmentVariable("ARK_MAA");
    static bool MaaAvailable(string dir)=>Path.IsPathFullyQualified(dir)&&File.Exists(Path.Combine(dir,"adb/platform-tools/adb.exe"));
    bool UseMaaFolder(string dir){
        bool valid=MaaAvailable(dir);
        if(!preview)Environment.SetEnvironmentVariable("ARK_MAA",valid?dir:originalMaa,EnvironmentVariableTarget.Process);
        return valid;
    }
    void Settings(){
        var body=new StackPanel{MaxWidth=820,HorizontalAlignment=HorizontalAlignment.Stretch};
        body.Children.Add(Label("MuMu 连接",15,true));
        var line=Row();line.Margin=new Thickness(0,10,0,3);line.Children.Add(Label("本机 ADB 端口　"));
        var edit=new TextBox{Width=90,MaxLength=5,Text=port};line.Children.Add(edit);
        var apply=Btn("保存",()=>{
            if(!ValidPort(edit.Text)){MessageBox.Show(this,"请填写 1024 至 65535 的本机端口，不能使用 5037。");return;}
            port=int.Parse(edit.Text).ToString();Reset();Save();Go("home");Log("已保存 MuMu 端口 "+port+"。");
        });
        apply.Margin=new Thickness(10,0,0,0);line.Children.Add(apply);body.Children.Add(line);
        body.Children.Add(Label("默认 16384。可在 MuMu 多开器中查看实例的 ADB 调试端口。",12,false,"Muted",5));
        var picker=new DockPanel{Margin=new Thickness(0,10,0,0)};
        var choose=Btn("选择 MAA 目录",()=>{
            var dialog=new OpenFolderDialog{Title="选择受信任的 MAA 安装目录"};
            if(dialog.ShowDialog(this)!=true)return;
            if(!UseMaaFolder(dialog.FolderName))throw new IOException("目录下未找到 adb\\platform-tools\\adb.exe，请选择包含 MAA.exe 的文件夹。");
            prefs["maa"]=dialog.FolderName;Save();Reset();Go("settings");
        });
        DockPanel.SetDock(choose,Dock.Right);picker.Children.Add(choose);
        var reset=Btn("恢复自动",()=>{
            prefs.Remove("maa");UseMaaFolder("");Save();Reset();Go("settings");
        },"Link");
        reset.Margin=new Thickness(0,0,10,0);DockPanel.SetDock(reset,Dock.Right);picker.Children.Add(reset);
        var selected=Val(prefs,"maa");
        picker.Children.Add(Label(selected==""?"ADB 工具　自动查找":(MaaAvailable(selected)?"MAA　":"目录已失效，已改为自动查找　")+selected,13,false,"Text"));
        body.Children.Add(picker);body.Children.Add(Divider(16));
        body.Children.Add(Label("本地引擎",15,true));
        body.Children.Add(Label($"卫戍助手 {Program.Version}　构建 {Program.BuildId(packageRoot)}",13,false,"Text",8));
        body.Children.Add(Label(Root,13,false,"Muted",5));
        body.Children.Add(Label(Equipped?LivePolicy+"联合模拟尚未通过整局验收。":"选择包含 tools 和 .runtime/ark-full 的 Ark-Auto 项目根目录。",13,false,"Muted",5));
        if(!Program.HasEngine(packageRoot)){
            var browse=Btn("选择本机项目目录",()=>{
                var pick=new OpenFolderDialog{Title="选择受信任的 Ark-Auto 项目目录"};
                if(pick.ShowDialog(this)!=true)return;
                var chosen=pick.FolderName;
                if(!Program.HasEngine(chosen)||!File.Exists(Path.Combine(chosen,"client/data/styles.json")))throw new IOException("未找到完整的本地引擎和流派目录。");
                prefs["root"]=chosen;Save();MessageBox.Show(this,"目录已保存，重新打开助手后生效。");
            });browse.Margin=new Thickness(0,8,0,0);body.Children.Add(browse);
        }
        body.Children.Add(Divider(16));body.Children.Add(Label("如何使用",15,true));
        body.Children.Add(Label("1　打开游戏，进入当前对局整备页。想先查盟约，可在本局信息页点击「读取本局」。",13,false,"Text",8));
        body.Children.Add(Label("2　选择流派或保持智能推荐。先看推荐再确认接管，借用信息可手动调整。",13,false,"Text",6));
        body.Children.Add(Label("3　PC 需要前台鼠标，切出游戏即停止。MuMu 可在这里停止。关闭助手也会请求停止。",13,false,"Text",6));
        body.Children.Add(Label("部分指挥官尚无识别模板。只接管当前对局，不自动匹配或续开。",12,false,"Muted",9));
        Page("设置",Scroll(body));
    }
}
