using System.Diagnostics;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;
using System.Windows.Media.Imaging;

namespace ArkAuto;

public partial class Shell : Window
{
    readonly bool preview;
    readonly string packageRoot;
    readonly Dictionary<string,CandidateStats> coverage;
    readonly string preferences;
    readonly JsonObject prefs;
    readonly DispatcherTimer poll = new(){ Interval=TimeSpan.FromMilliseconds(900) };
    readonly Dictionary<string,Button> navigation=new();
    Controller control=null!;
    JsonObject db=new(), pool=new(), info=new();
    JsonObject? live;
    JsonArray styles=new(), ranking=new();
    bool changing,busy,running,stopping,closing;
    string page="home",selection="auto",target="",lastReport="",port="16384";
    string Device=>Devices.SelectedIndex==1?"pc":"adb";
    string? beforeReplay;
    string DeviceText=>Device=="pc"?"官方 PC":"MuMu";
    bool Equipped=>Flag(db,"equipped");
    bool CatalogOnly=>Flag(db,"catalogOnly");
    bool Replay=>Flag(info,"replay");
    string Root="";
    string PreviewDir=>Path.Combine(packageRoot,".runtime/native-preview");
    static string Val(JsonNode? node,string key)=>node?[key]?.ToString()??"";
    static bool Flag(JsonNode? node,string key)=>node?[key]?.GetValue<bool>()==true;
    static string[] Values(JsonNode? node)=>(node as JsonArray)?.OfType<JsonValue>().Select(x=>x.ToString()).ToArray()??[];
    static string Words(IEnumerable<string> values,string separator=" · ")=>string.Join(separator,values.Where(s=>s.Length>0));
    static Brush BrushOf(string hex)=>(Brush)new BrushConverter().ConvertFromString(hex)!;
    Brush ColorOf(string key)=>(Brush)FindResource(key);
    static string Id(JsonNode? row)=>Val(row?["style"],"id");
    static bool Allowed(JsonNode? row)=>Val(row?["style"],"status")=="rules"&&Val(row,"blocked").Length==0;
    JsonObject? Best => ranking.OfType<JsonObject>().FirstOrDefault(Allowed);
    JsonObject? Current => selection=="auto"?Best:ranking.OfType<JsonObject>().FirstOrDefault(v=>Id(v)==selection);
    bool HasEvidence=>Flag(Best,"evidence")&&Values(Best?["reasons"]).Length>0;
    JsonObject FindStyle(string id)=>styles.OfType<JsonObject>().First(s=>Val(s,"id")==id);
    Task<JsonNode?> Call(string action,JsonObject? payload=null)=>control.Request(action,payload??new());
    public Shell(string root,bool smoke)
    {
        preview=smoke; packageRoot=root;
        coverage=CandidateStats.Read(root);
        preferences=smoke?Path.Combine(PreviewDir,"preferences.json"):
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ArkAuto","preferences.json");
        prefs=new();
        if(!preview&&Controller.HasPool(root)&&File.Exists(preferences)){
            try {prefs=JsonNode.Parse(File.ReadAllText(preferences))?.AsObject()??new();}catch(Exception e) when(e is IOException or System.Text.Json.JsonException){}
        }
        InitializeComponent();
        VersionLabel.Text=Program.Version;
        Title="卫戍助手 "+Program.Version+" · squad-10 与 13 流派试评";
        ApplyTheme(Val(prefs,"theme")=="dark");
        if(!preview)UseMaaFolder(Val(prefs,"maa"));
        if(int.TryParse(Val(prefs,"after"),out var after)&&after is >=0 and <=2)After.SelectedIndex=after;
        if(preview){ ShowInTaskbar=false;WindowStartupLocation=WindowStartupLocation.Manual;Left=-6000;Top=-6000; }
        else {
            var area=SystemParameters.WorkArea;
            Width=Math.Min(Width,area.Width);Height=Math.Min(Height,area.Height);
        }
        StateChanged+=(_,_)=>{
            ClearHandoffBadge();
            MaxBtn.Content=WindowState==WindowState.Maximized?"\uE923":"\uE922";
            Frame.Margin=WindowState==WindowState.Maximized?new Thickness(7):new Thickness(0);
        };
        Closing+=WindowClosing;
        poll.Tick+=async (_,_)=>await UpdateStatus();
        Loaded+=async (_,_)=>{
            try{
                var linked=Val(prefs,"root");
                Root=!Controller.HasPool(root)||Program.HasEngine(root)||string.IsNullOrWhiteSpace(linked)||!Program.HasEngine(linked)?root:linked;
                control=new Controller(Root,this,preview);
                db=(await Call("init"))!.AsObject();pool=db["pool"]!.AsObject();styles=db["styles"]!.AsArray();
                if(CatalogOnly){
                    Title="卫戍助手 "+Program.Version+" · 只读流派库";
                    Caption.Text="—   只读流派库";
                    Home.IsEnabled=false;
                    var notice=Label("当前缺少卡池和实机引擎，仅可查阅流派与攻略来源。",12,false,"Muted");
                    notice.Margin=new Thickness(28,6,0,0);
                    NavTop.Children.Add(notice);
                    Go("library");
                    if(preview)await Smoke();
                    return;
                }
                port=ValidPort(Val(prefs,"port"))?Val(prefs,"port"):"16384";
                selection=styles.Any(s=>Val(s,"id")==Val(prefs,"style")&&Val(s,"status")=="rules")?Val(prefs,"style"):"auto";
                changing=true;Devices.SelectedIndex=Val(prefs,"device")=="pc"?1:0;changing=false;
                AddNav("home","一键接管");
                AddNav("library","流派库");
                AddNav("training","训练计划");
                AddNav("records","运行记录");
                AddNav("settings","设置");
                Go("home"); RefreshPlan();
                Log(Program.Version+"  ·  构建 "+Program.BuildId(packageRoot));
                Log(control.Squad10Ready?"squad-10 权重已核对，可在联合接管时选择。":
                    Equipped?"本地模型已就绪。":"请在设置中选择已有的 Ark-Auto 目录。",Equipped?"ok":"warn");
                Log("当前设备为 "+DeviceText+(Device=="pc"?" 客户端。":"，端口 "+port+"。"));
                Log("进入卫戍协议整备页后，点击「开始任务」。");
                if(db["records"]?.AsArray().FirstOrDefault() is JsonObject last&&Val(last,"state")=="interrupted")
                    Log("上次任务中断，未收到结算回执。详情见运行记录。","warn");
                if(preview)await Smoke();
            }catch(Exception ex){Fail(ex);}
        };
    }
    void WindowClosing(object? sender,System.ComponentModel.CancelEventArgs e){
        if(e.Cancel)return;
        if(running){
            stopRequested=stopping=true;
            captureAfterSupply=false;
        }
        try{control?.Stop();}
        catch(Exception ex){
            e.Cancel=true;
            if(running){
                StopUnconfirmed(ex.Message);
                poll.Start();
            }else Log("关闭前未能核对任务状态，窗口已保留。"+ex.Message,"warn");
            return;
        }
        closing=true;
        poll.Stop();
    }
    void Fail(Exception e){
        if(preview){Directory.CreateDirectory(PreviewDir);File.WriteAllText(Path.Combine(PreviewDir,"error.txt"),e.ToString());Application.Current.Shutdown(2);}
        else { MessageBox.Show(this,e.GetBaseException().Message,"卫戍助手");Close(); }
    }
    void Save(){
        if(preview||CatalogOnly)return;
        prefs["device"]=Device;prefs["port"]=port;if(!Replay)prefs["style"]=selection;
        try {
            Directory.CreateDirectory(Path.GetDirectoryName(preferences)!);
            File.WriteAllText(preferences+".tmp",prefs.ToJsonString());File.Move(preferences+".tmp",preferences,true);
        } catch(Exception e){Log("设置未保存　"+e.Message,"warn");}
    }
    static bool ValidPort(string value)=>int.TryParse(value,out var n)&&n is >=1024 and <=65535 and not 5037;
    void MinimizeApp(object sender,RoutedEventArgs e)=>WindowState=WindowState.Minimized;
    void MaximizeApp(object sender,RoutedEventArgs e)=>WindowState=WindowState==WindowState.Maximized?WindowState.Normal:WindowState.Maximized;
    void CloseApp(object sender,RoutedEventArgs e)=>Close();
    void AddNav(string id,string label){
        var button=new Button{Style=(Style)FindResource("Nav"),Content=label};
        button.Click+=(_,_)=>Go(id);navigation[id]=button;NavTop.Children.Add(button);
    }
    void Go(string id){
        if(busy||running||(CatalogOnly&&id!="library"))return;
        foreach(var (key,but) in navigation){
            but.SetResourceReference(ForegroundProperty,key==id?"Accent":"Text");
            if(key==id)but.SetResourceReference(BorderBrushProperty,"Accent");
            else but.BorderBrush=Brushes.Transparent;
        }
        page=id;Other.Children.Clear();Home.Visibility=id=="home"?Visibility.Visible:Visibility.Collapsed;
        Other.Visibility=id=="home"?Visibility.Collapsed:Visibility.Visible;
        switch(id){case "library":Library();break;case "training":Training();break;case "settings":Settings();break;case "records":Records();break;}
    }
    void SeeLibrary(object sender,RoutedEventArgs e)=>Go("library");
    readonly List<(string time,string text,string tone)> entries=new();
    void ClearLog(object sender,RoutedEventArgs e){entries.Clear();LogRows.Children.Clear();}
    string PlainLog()=>string.Join(Environment.NewLine,entries.Select(x=>x.time+"  "+x.text));
    async void CopyLog(object sender,RoutedEventArgs e){
        if(preview||entries.Count==0||sender is not Button button)return;
        try{
            Clipboard.SetText(PlainLog());button.Content="已复制";
            await Task.Delay(1200);button.Content="复制";
        }catch(Exception){Log("剪贴板被占用，请重试。","warn");}
    }
    void Log(string text,string tone=""){
        var entry=(DateTime.Now.ToString("HH:mm:ss"),text,tone);
        entries.Add(entry);RenderLog(entry);
        if(entries.Count>150){entries.RemoveAt(0);LogRows.Children.RemoveAt(0);}
        LogView.ScrollToEnd();
    }
    void RenderLog((string time,string text,string tone) e){
        var line=new DockPanel{Margin=new Thickness(0,2,3,5)};
        line.Children.Add(new TextBlock{Text=e.time,FontFamily=new FontFamily("Segoe UI"),
            Width=59,FontSize=12,Foreground=ColorOf("Muted"),VerticalAlignment=VerticalAlignment.Top,Margin=new Thickness(0,1,0,0)});
        line.Children.Add(new TextBlock {Text=e.text,Foreground=e.tone switch{"ok"=>ColorOf("Success"),"warn"=>ColorOf("Warning"),_=>ColorOf("Muted")},
            TextWrapping=TextWrapping.Wrap,LineHeight=19});
        LogRows.Children.Add(line);
    }
    void LampState(string text,bool on=false){
        Status.Text=text;Lamp.Fill=on?ColorOf("Success"):BrushOf("#98A3AE");
    }
    void Buttons(){
        Options.IsEnabled=MatchOptions.IsEnabled=!busy&&!running;
        Launch.IsEnabled=Observe.IsEnabled=Devices.IsEnabled=!Replay;
        After.IsEnabled=!Replay&&!Guided;
        WaitJoint.Visibility=CanWaitJoint&&!running?Visibility.Visible:Visibility.Collapsed;
        WaitJoint.IsEnabled=!running&&!busy&&!stopping&&Equipped;
        JointHint.Visibility=awaitingJoint&&running&&!stopRequested?Visibility.Visible:Visibility.Collapsed;
        foreach(var n in navigation.Values)n.IsEnabled=!busy&&!running;
        Start.IsEnabled=!stopping&&!busy;
        ThemeButton.IsEnabled=!busy&&!running;
        StartText.Text=stopping?"正在停止":running?(stopRequested?"重试停止":lessonActive?"停止辅助":awaitingJoint?"停止等待":"停止接管"):busy?"正在读取":Replay?"退出回放":CanLesson?"辅助入门":Guided?"重新读取":!Equipped?"设置引擎目录":"开始任务";
        StartIcon.Text=running?"\uE71A":busy?"\uE895":Replay?"\uE72B":Guided&&!CanLesson?"\uE72C":"\uE768";
        Start.Background=BrushOf(running?"#B13C34":"#0078D4");
        if(handoffSampling){
            WaitJoint.Visibility=Visibility.Collapsed;
            Start.IsEnabled=!endingSample&&!closing;
            StartIcon.Text="\uE71A";Start.Background=BrushOf("#B13C34");
            StartText.Text=endingSample?"正在停止":"停止采样";
        }
        ResumeLive.Visibility=info.Count>0&&!running&&!busy?Visibility.Visible:Visibility.Collapsed;
        ResumeLive.Content=Replay?"退出回放":"重置本局";
    }
    void RefreshPlan(){
        if(CatalogOnly)return;
        ranking=Strategy.Rank(pool,styles,info);
        changing=true;Plans.Items.Clear();
        AddPlan("auto","智能推荐","","根据当前盟约、指挥官和已有干员推荐");
        foreach(var r in ranking.OfType<JsonObject>().Where(x=>Val(x["style"],"status")=="rules")){
            var suffix=!Allowed(r)?"受限":Id(r)==Id(Best)&&HasEvidence?"推荐":"";
            AddPlan(Id(r),Val(r["style"],"name"),suffix,Allowed(r)?Val(r["style"],"summary"):Val(r,"blocked"));
        }
        Plans.SelectedItem=Plans.Items.OfType<ListBoxItem>().FirstOrDefault(x=>x.Tag.ToString()==selection)??Plans.Items[0];
        Plans.ScrollIntoView(Plans.SelectedItem);
        changing=false;
        Caption.Text="—   "+(Replay?"历史回放":Device=="pc"?"官方 PC":"MuMu  "+port)+"    ·    "+
            (!Equipped?"未连接引擎":Val(info,"mode")=="training"?"入门引导":
                "默认 "+AlphaModel.Name(AlphaModel.Default)+(control.Squad10Ready?" · squad-10 可选":""));
        Launch.Content=Device=="pc"?"鹰角启动器":"启动 MuMu";
        var ban=Values(info["disabled"]).Select(k=>Val(pool["bonds"],k)).ToArray();
        var loan=Values(info["borrowed"]).Select(k=>Val(pool["bonds"],k)).ToArray();
        MatchMode.Text=info["modeId"]==null?"等待读取":Words([Strategy.ModeName(info),info["round"]!=null?"第 "+Val(info,"round")+" 回合":""]);
        DevicePanel.Visibility=Replay?Visibility.Collapsed:Visibility.Visible;
        ReplayDevice.Visibility=Replay?Visibility.Visible:Visibility.Collapsed;
        ReplayDevice.Text=Val(info,"label")+"　·　回放";
        MatchMode.ToolTip=MatchMode.Text;
        var commander=Val(pool["bands"],Val(info,"commander"));
        Commander.Text=commander!=""?commander:"—";
        BondStatus.Text=info.Count==0?"自动识别":Flag(info,"corrected")?"已手动调整":Flag(info,"known")?"已读取":"待补充";
        Pacts.Text=info.Count==0?"禁用盟约会在读取时识别，可借用的盟约请手动标记。":
           Words([ban.Length>0?"禁用　"+string.Join("、",ban):Flag(info,"known")?"无禁用盟约":"禁用信息不完整",loan.Length>0?"借用　"+string.Join("、",loan):""],"\n");
        Pacts.ToolTip=Pacts.Text;
        RenderGuide();
        Summary();Buttons();
    }
    void AddPlan(string id,string name,string note,string hint){
        var panel=new DockPanel();
        if(note!=""){
            var tag=new TextBlock{Text=note,FontSize=12,Margin=new Thickness(3,0,6,0)};
            tag.SetResourceReference(TextBlock.ForegroundProperty,note=="推荐"?"Success":"Muted");
            DockPanel.SetDock(tag,Dock.Right);panel.Children.Add(tag);
        }
        panel.Children.Add(new TextBlock{Text=name});
        var item=new ListBoxItem{Content=panel,Tag=id,ToolTip=hint};
        System.Windows.Automation.AutomationProperties.SetName(item,name+note);
        Plans.Items.Add(item);
    }
    void Summary(){
        if(Guided)return;
        var current=Current;
        var style=current?["style"];
        string why=Words(Values(current?["reasons"]).Concat(Values(current?["notes"])));
        SeePlan.Visibility=selection=="auto"&&!HasEvidence||current==null?Visibility.Collapsed:Visibility.Visible;
        CoreLine.Text="";Desc.ToolTip=null;
        if(current==null){Brief.Text="暂无匹配流派";Desc.Text="请核对本局盟约或清除手工配置。";return;}
        if(selection=="auto"&&!HasEvidence){
            Brief.Text="智能推荐";
            Desc.Text="根据本局盟约、指挥官和已有干员推荐流派。确认前可以改选。";
            CoreLine.Text="仅接管本局，不会自动匹配。";
        }else{
            Brief.Text=(selection=="auto"?"推荐  ·  ":"已选  ·  ")+Val(style,"name");
            Desc.Text=Words([Val(current,"blocked"),why.Length>0?why:Val(style,"summary")],"\n");
            CoreLine.Text="核心　"+Words(Values(style?["core"]),"、");
        }
        Desc.ToolTip=Desc.Text;
    }
    void Reset(){
        if(Replay&&beforeReplay!=null)selection=beforeReplay;
        beforeReplay=null;
        live=null;info=new();target="";RefreshPlan();LampState("待机");
    }
    void ResetClick(object sender,RoutedEventArgs e)=>Reset();
    void DeviceChanged(object sender,SelectionChangedEventArgs e){
        if(changing||Devices.SelectedIndex<0)return;
        Reset();Save();Log("已切换至 "+DeviceText+"。");
    }
    void PlanChanged(object sender,SelectionChangedEventArgs e){
        if(changing||Plans.SelectedItem is not ListBoxItem item)return;
        selection=item.Tag.ToString()!;Summary();if(!Replay)Save();
    }
    async void OpenDevice(object sender,RoutedEventArgs e){
        if(Replay||preview)return;
        try {await Call("launcher",new(){["device"]=Device});Log("已请求启动"+DeviceText+"，请进入当前局整备页。");}
        catch(Exception ex){Log(ex.Message,"warn");}
    }
    async void ReadClick(object sender,RoutedEventArgs e)=>await ReadMatch();
    async Task<bool> ReadMatch(){
        if(busy||running||preview||Replay)return false;
        if(!Equipped){Go("settings");return false;}
        busy=true;live=null;Buttons();LampState("读取中");Log("正在读取"+DeviceText+"画面…");
        try{
            if(Device=="pc"){
                var found=(await Call("list"))!.AsObject();
                if(!Flag(found,"ok"))throw new Exception(Val(found,"message"));
                var wins=found["devices"]!.AsArray().Where(w=>Val(w,"device")=="pc").ToArray();
                if(wins.Length!=1)throw new Exception(wins.Length==0?"未发现明日方舟 PC 客户端，请先进入游戏。":"发现多个游戏窗口，请只保留一个。");
                target=Val(wins[0],"token");
            }else target="127.0.0.1:"+port;
            var data=(await Call("probe",new(){["device"]=Device,["token"]=target}))!.AsObject();
            if(closing)return false;
            if(!Flag(data,"ok"))throw new Exception(Val(data,"message"));
            live=data;
            db["locks"]=data["locks"]?.DeepClone();
            var old=info;info=Strategy.Combine(old,data,Environment.TickCount64);
            if(Val(old,"source")=="manual"&&!Guided){
                info["borrowed"]=new JsonArray(Values(old["borrowed"]).Except(Values(data["disabled"])).Select(s=>(JsonNode?)s).ToArray());
                if(!Flag(info,"known")&&Values(info["disabled"]).Length==0){
                    info["disabled"]=old["disabled"]?.DeepClone();info["known"]=Flag(old,"known");info["corrected"]=true;
                }
            }
            RefreshPlan();
            if(Guided){
                live=null;
                LampState(CanLesson?"可辅助":"仅查看");
                Log(Val(info,"message"));
                return false;
            }
            var ready=Flag(data,"ready");
            bool clockBlocked=ready&&Device=="pc"&&Val(data,"mode")=="joint"&&data.ContainsKey("clockWarning");
            if(clockBlocked)data["ready"]=false;
            var title=Words([Strategy.ModeName(info),info["round"]!=null?"第 "+Val(info,"round")+" 回合":"",Val(pool["bands"],Val(info,"commander"))]);
            Log(title,ready?"ok":"");LampState(ready?"整备中":"已读取",true);
            if(!ready||!Flag(info,"known"))Log(Val(data,"message"));
            if(HasEvidence)Log("推荐 "+Val(Best?["style"],"name")+"　"+Words(Values(Best?["reasons"])),"ok");
            if(clockBlocked){
                LampState("倒计时待核对",true);
                Log(Val(data,"clockWarning")=="short"
                    ?"估计整备余时不超过 5 秒。请先手动处理本轮，下一轮再读取。"
                    :"本帧未读清整备倒计时。请保持右上角无遮挡并重新读取。","warn");
                return false;
            }
            return ready;
        }catch(Exception e){Reset();Log(e.Message,"warn");LampState("未连接");return false;}
        finally {busy=false;Buttons();}
    }
    async void StartClick(object sender,RoutedEventArgs e){
        if(handoffSampling){StopHandoffSample();return;}
        if(busy||stopping||preview||closing)return;
        if(running){
            stopRequested=stopping=true;
            captureAfterSupply=false;
            Buttons();LampState("正在停止");
            JsonNode? result;
            try{result=await Call("stop");}
            catch(Exception ex){StopUnconfirmed(ex.Message);return;}
            if(result is JsonObject status&&ReportFlag(status,"active")&&ReportFlag(status,"stopSent")){
                Log(ReportText(status,"message"));
                RenderRunDetails(status,true);
            }
            return;
        }
        stopRequested=captureAfterSupply=false;
        if(Replay){Reset();return;}
        if(CanLesson){await StartLesson();return;}
        if(Guided){await ReadMatch();return;}
        if(!Equipped){Go("settings");return;}
        if(!Flag(live,"ready")||Environment.TickCount64-(info["at"]?.GetValue<long>()??0)>15000){
            if(!await ReadMatch())return;
        }
        if(live==null||closing)return;
        if(Current==null){Log("没有可用流派，请检查禁用列表。","warn");return;}
        var block=Strategy.LaunchBlock(info,live,Current,Device,target,Equipped);
        if(block!=""){Log(block,"warn");return;}
        var unlock=Flag(db["locks"],Device);
        var stopVersion=Val(db["locks"],Device+"Version");
        // Bind consent to the four values displayed before entering the modal loop.
        var captureContext=new JsonObject();
        foreach(var key in new[]{"modeId","stageId","commander","round"})
            captureContext[key]=live[key]?.DeepClone();
        var style=Confirm(unlock);
        if(style==null||closing||live==null){captureAfterSupply=false;return;}
        busy=true;Buttons();
        try{
            var mode=Val(live,"mode");
            var options=new JsonObject{["device"]=Device,["token"]=target,["mode"]=mode,
                ["alphaModel"]=alphaModel,["alphaModelSha256"]=AlphaModel.Hash(alphaModel),
                ["style"]=style,["confirm"]=true,["unlock"]=unlock,["stopVersion"]=stopVersion,["allowPivot"]=allowPivot,["preferReward"]=preferReward,
                ["reverse"]=reverse,["boardEvidence"]=boardEvidence,["squad10"]=squad10,["alliance13"]=alliance13};
            if(captureAfterSupply){
                options["captureAfterSupply"]=true;
                options["captureContext"]=captureContext;
            }
            var result=(await Call("start",options))!.AsObject();
            TrackRun(result,mode);
            ObserveAttachment(result);
            Log("已请求 "+AlphaModel.Name(alphaModel)+"，本局选择 "+Val(ReportStyle(style),"name")+"。");
            if(captureAfterSupply)Log("仅本局允许补给交接采样。轮到自己时请手动完成补给，助手不会自动续局。");
            if(squad10)Log("已请求 squad-10。实际评分和采纳情况见本局记录。");
            if(alliance13)Log("已开启 13 流派试评，建议仅写入运行记录。");
            if(reverse)Log("本局已请求自动搭阵与电表倒转。买卖核实后计入运行记录。");
            if(!running){await FinishRun(result);return;}
            CoreLine.Text="";poll.Start();
            if(Unverified(result)||!ReportFlag(result,"active"))ShowHandoff("待核对","未确认控制进程状态，请勿重复启动。");
            else if(Val(result,"state") is "done" or "error" or "stopped" or "interrupted" or "unknown")LampState("等待退出");
            else LampState("接管中",true);
        }catch(Exception ex){captureAfterSupply=false;ShowHandoff("启动中断",ex.Message+" 请先检查任务状态，勿重复启动。");}
        finally{live=null;busy=false;Buttons();}
    }
    static string ReverseMetrics(JsonNode s) {
        var summary=Val(s,"reverseSummary");
        if(Val(s,"mode")=="joint"||(!ReportFlag(s,"reverseRequested")&&summary==""&&
           (s["reverseTrades"]?.ToString()??"0")=="0"))return "";
        // A planned trade can outlive the failed operation. Keep the verified total.
        if(summary.Length>0&&Val(s,"state") is ("stopped" or "error" or "interrupted" or "unknown"))
            summary="末笔交易请核对余额和手牌，勿重复买卖。";
        return Words(["倒转已核实 "+(s["reverseTrades"]??0)+" 次买卖",summary],"　");
    }
    static string SessionMetrics(JsonNode s) {
        string capture=s["capture"]?.ToString() switch {
            "mumu"=>"MuMu 增强截图", "adb"=>"ADB 截图", "win32"=>"PC 窗口截图", _=>""
        };
        if(capture=="")return "";
        var n=(s["readyRounds"] as JsonArray)?.Count??0;
        return $"{capture}　就绪 {n} 次　超时保护 {s["cutoffs"]??0} 次　重读 {s["recoveries"]??0} 次";
    }
    // Use the existing dispatcher callback for fast handoff, keeping the timer as fallback.
    internal void RefreshWorkerExit()=>_=UpdateStatus();
    async Task UpdateStatus(){
        if(!running||closing||updatingStatus)return;
        updatingStatus=true;
        try{
            var s=(await Call("status"))!.AsObject();
            if(closing||!running)return;
            if(s["active"] is not JsonValue flag||!flag.TryGetValue<bool>(out var active))
                throw new InvalidDataException("缺少有效的进程状态。");
            if(!active&&!lessonActive){
                await FinishRun(s);
                return;
            }
            // A stop delivery warning takes precedence over prewarm and lesson progress.
            var retryStop=ReportFlag(s,"stopWriteUnconfirmed");
            if(active&&(retryStop||ReportFlag(s,"stopSent"))){
                stopRequested=true;
                stopping=!retryStop;
                captureAfterSupply=false;
                ObserveSupplyExit(s);
                Buttons();
                LampState(retryStop?"待核对":"正在停止");
                RenderRunDetails(s,true);
                return;
            }
            ObserveAttachment(s);
            if(HoldBriefing(s))return;
            if(!lessonActive&&!CanShowProgress(s))throw new InvalidDataException("控制进程仍在运行，无法核实本次回执。");
            var progress=Val(s,"message");
            if(active&&runMode=="joint"&&Val(s,"state")=="running"&&CurrentRun(s)){
                progress=progress switch {
                    "棋盘、手牌和道具已核对，继续整备"=>"已重读棋盘、手牌和道具，购卡结果仍需核对。",
                    "已阻止重复购卡并就绪"=>"已阻止重复购卡，本回合已就绪。购卡结果仍需核对。",
                    "调阵方向未确认，重新读取棋盘"=>"调阵方向未确认，正在重读棋盘，请勿重复拖动。",
                    _=>progress
                };
            }
            var message=Words([s["round"]!=null?"第 "+Val(s,"round")+" 回合":"",progress]);
            bool pending=active&&Val(s,"state") is ("starting" or "running" or "");
            if((lessonActive||pending&&!stopRequested)&&message.Length>0&&message!=lastReport){
                Log(message,Val(s,"state")=="error"?"warn":ReportFlag(s,"waitingBriefing")?"ok":"");lastReport=message;
            }
            if(lessonActive){
                RenderLessonStatus(s,active);
                if(!active)db["records"]=await Call("history");
                return;
            }
            if(jointPlan!=null&&RenderJoint(s))return;
            LampState(stopRequested?"正在停止":pending?"接管中":"等待退出",pending&&!stopRequested);
            RenderRunDetails(s,true);
        }catch(Exception ex){
            if(jointPlan==null)captureAfterSupply=false;
            else if(runDevice=="adb")briefingStopSeen=true;
            if(lastReport!=ex.Message){
                lastReport=ex.Message;
                awaitingJoint=false;Buttons();
                LampState("待核对");
                Log("任务状态读取失败，尚未确认退出。请勿重复操作。"+ex.Message,"warn");
            }
        }finally{updatingStatus=false;}
    }
}
