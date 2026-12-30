using System.Diagnostics;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using System.Text.Json;

namespace ArkAuto;

internal sealed partial class Controller
{
    // Only the isolated smoke controller can seed a simulated probe. It cannot launch a worker.
    internal void SetSmokePreparation(JsonObject? snapshot)
    {
        if(!smoke)throw new InvalidOperationException("仅允许在界面验收时使用模拟整备页。");
        verified=snapshot?.DeepClone().AsObject();
        seen=Environment.TickCount64;
    }
}

public partial class Shell
{
    // Runs in its own settings/log directory and with all controller calls to devices disabled.
    async Task Smoke()
    {
        Directory.CreateDirectory(PreviewDir);
        static void Check(bool ok,string name) {if(!ok)throw new Exception("验收失败　"+name);}
        static IEnumerable<T> Elements<T>(DependencyObject parent) where T:DependencyObject{
            if(parent is T item)yield return item;
            for(int i=0;i<VisualTreeHelper.GetChildrenCount(parent);i++)
                foreach(var child in Elements<T>(VisualTreeHelper.GetChild(parent,i)))yield return child;
        }
        static IEnumerable<string> PageText(DependencyObject parent)=>Elements<TextBlock>(parent).Select(t=>t.Text);
        if(CatalogOnly){
            await Dispatcher.InvokeAsync(UpdateLayout,DispatcherPriority.ApplicationIdle);
            Check(control.CatalogOnly&&!Equipped&&!control.Squad10Ready&&!control.AllianceReady
                  &&page=="library"&&Home.Visibility==Visibility.Collapsed&&!Home.IsEnabled
                  &&ranking.Count==0&&Best==null&&Current==null&&!running,"只读流派库入口");
            var catalog=Elements<ListBox>(Other).Single();
            var search=Elements<TextBox>(Other).Single();
            Check(catalog.Items.Count==styles.Count&&styles.Count>0,"目录完整");
            for(var i=0;i<styles.Count;i++){
                catalog.SelectedIndex=i;
                UpdateLayout();
                Check(PageText(Other).Contains(Val(styles[i],"name"))&&PageText(Other).Contains("攻略来源")
                      &&!Elements<Button>(Other).Any(b=>b.Content?.ToString() is
                          "前往一键接管" or "选用此流派" or "加入训练计划" or "移出训练计划"),"流派只读详情");
            }
            search.Text="电表倒转";
            Check(catalog.Items.Count==1&&Id((JsonObject)((ListBoxItem)catalog.SelectedItem).Tag)=="meter","只读检索");
            search.Text="";
            Go("home");RefreshPlan();
            Check(page=="library"&&ranking.Count==0&&catalog.Items.Count==styles.Count,"只读导航");
            var blocked=0;
            foreach(var op in new[]{"start","lesson","waitJoint","probe","image","list","launcher","candidate","audit","folder"}){
                try{await Call(op);throw new Exception("只读操作未阻止 "+op);}
                catch(InvalidOperationException ex) when(ex.Message.StartsWith("只读流派库")){blocked++;}
            }
            await Shot("library");
            File.WriteAllText(Path.Combine(PreviewDir,"check.json"),JsonSerializer.Serialize(new {
                passed=true,engine=false,catalogOnly=true,native=true,styles=styles.Count,ranked=ranking.Count,blocked
            }));
            Application.Current.Shutdown(0);
            return;
        }
        Recovery.SelfTest();
        const string sample="""{"schema":1,"styles":{"court":{"batch":"test","samples":78,"n":48,"changed":10,"both":28,"formedBoth":1,"max":365,"pass":false}}}""";
        var example=CandidateStats.Parse(sample)["court"];
        Check(example.Summary=="训练样本 78 条　干预 10/48　双通 28/48　成型且双通 1/48　主盟约最高 365 层"&&
              example.Status=="未通过筛选","离线候选字段");
        Check(CandidateStats.Read(Path.Combine(PreviewDir,Guid.NewGuid().ToString("N"))).Count==0&&
              CandidateStats.Parse("{").Count==0&&CandidateStats.Parse(sample.Replace("schema","version")).Count==0&&
              CandidateStats.Parse(sample.Replace("Both\":1","Both\":29")).Count==0&&
              CandidateStats.Parse(sample.Replace("false","null")).Count==0,"旧包与无效离线记录");
        var measured=styles.OfType<JsonObject>().Where(s=>Val(s,"status")=="rules"&&coverage.ContainsKey(Val(s,"id")))
            .Select(s=>coverage[Val(s,"id")]).ToArray();
        async Task Shot(string name){
            await Dispatcher.InvokeAsync(UpdateLayout,DispatcherPriority.ApplicationIdle);
            var bmp=new RenderTargetBitmap((int)Frame.ActualWidth,(int)Frame.ActualHeight,96,96,PixelFormats.Pbgra32);
            bmp.Render(Frame);var codec=new PngBitmapEncoder();codec.Frames.Add(BitmapFrame.Create(bmp));
            using var file=File.Create(Path.Combine(PreviewDir,name+".png"));codec.Save(file);
        }
        void DialogShot(Window dialog,string name){
            var body=(FrameworkElement)dialog.Content;
            var bitmap=new RenderTargetBitmap((int)body.ActualWidth,(int)body.ActualHeight,96,96,PixelFormats.Pbgra32);
            var background=new DrawingVisual();
            using(var drawing=background.RenderOpen())
                drawing.DrawRectangle(dialog.Background,null,new Rect(0,0,body.ActualWidth,body.ActualHeight));
            bitmap.Render(background);
            bitmap.Render(body);
            var encoder=new PngBitmapEncoder();
            encoder.Frames.Add(BitmapFrame.Create(bitmap));
            using var file=File.Create(Path.Combine(PreviewDir,name+".png"));
            encoder.Save(file);
        }
        var alphaChoices=new JsonArray();
        void RecordAlpha(JsonObject request,string expected){
            Check(AlphaModel.Matches(request,expected),"基础模型与单局请求一致");
            alphaChoices.Add(new JsonObject{
                ["alphaModel"]=Val(request,"alphaModel"),["alphaModelSha256"]=Val(request,"alphaModelSha256"),
                ["mode"]=Val(request,"mode"),["device"]=Val(request,"device"),["style"]=Val(request,"style"),
                ["modeId"]=Val(request,"modeId"),["squad10"]=Flag(request,"squad10"),["reverse"]=Flag(request,"reverse"),
                ["start"]=Val(request,"start")==""?"attach":Val(request,"start")
            });
        }
        void CheckChoice(Window dialog,string choice,string? shot=null){
            var buttons=Elements<RadioButton>(dialog).Where(c=>c.Name.StartsWith("Alpha",StringComparison.Ordinal)).ToArray();
            Check(buttons.Select(c=>c.Name).SequenceEqual(new[]{"Alpha040","Alpha032","Alpha030"})&&
                buttons.All(c=>c.IsEnabled)&&SelectedModel(buttons)=="econ-v0.4.0","每局默认 0.4.0 并可选两版历史模型");
            buttons.Single(c=>(string)c.Tag==choice).IsChecked=true;
            Check(SelectedModel(buttons)==choice,"三版基础模型互斥");
            if(shot==null)return;
            dialog.UpdateLayout();
            DialogShot(dialog,shot);
            var confirm=Elements<Button>(dialog).Single(c=>c.Content?.ToString() is "接管本局" or "开始预热");
            dialog.SizeToContent=SizeToContent.Manual;
            dialog.Height=Math.Min(MinHeight,dialog.MaxHeight);
            dialog.UpdateLayout();
            var body=(FrameworkElement)dialog.Content;
            bool Visible(FrameworkElement el){
                var origin=el.TranslatePoint(new Point(),body);
                return el.IsVisible&&el.IsEnabled&&origin.X>=0&&origin.Y>=0&&el.ActualWidth>0&&el.ActualHeight>0&&
                    origin.X+el.ActualWidth<=body.ActualWidth+1&&origin.Y+el.ActualHeight<=body.ActualHeight+1;
            }
            Check(buttons.All(Visible)&&Visible(confirm)&&dialog.ActualHeight<=MinHeight+1,
                "最小高度模型切换与确认按钮可用");
            DialogShot(dialog,shot+"-compact");
        }
        void CheckOtherModels(JsonObject original,string selected){
            foreach(var id in AlphaModel.Choices.Where(id=>id!=selected)){
                _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
                    var dialog=OwnedWindows.OfType<Window>().Single();
                    var squad=Elements<CheckBox>(dialog).SingleOrDefault(c=>c.Name=="Squad10");
                    if(squad?.IsChecked==true){
                        squad.IsChecked=false;
                        squad.RaiseEvent(new RoutedEventArgs(CheckBox.ClickEvent));
                    }
                    CheckChoice(dialog,id);
                    if(squad!=null)Check(PageText(dialog).Any(t=>t.Contains("本局由 "+AlphaModel.Name(id)+" 决策")),"底模提示跟随选择");
                    dialog.DialogResult=true;
                }));
                Check(Confirm(false)==selection&&alphaModel==id&&!squad10&&!alliance13&&!reverse,"再次确认选择的模型");
                var request=original.DeepClone().AsObject();
                request["alphaModel"]=alphaModel;request["alphaModelSha256"]=AlphaModel.Hash(alphaModel);
                RecordAlpha(control.SessionRequest(request,FindStyle(selection),live,500),id);
            }
        }
        Check(Devices.SelectedIndex==0&&selection=="auto"&&Plans.Items.Count==14&&styles.Count==15,"首屏");
        Check(WaitJoint.Visibility==Visibility.Visible&&StartText.Text==(Equipped?"开始任务":"设置引擎目录"),"MuMu 联合入口");
        var plan=new JsonObject {["device"]="adb",["token"]=Controller.JointToken,["mode"]="joint",["confirm"]=true};
        var opening=control.BriefingRequest(plan);
        Check(AlphaModel.Matches(opening,"econ-v0.4.0"),"预热默认使用 0.4.0");
        foreach(var id in AlphaModel.Choices){
            if(Equipped)AlphaModel.Verify(Root,id);
            var row=new JsonObject{["alphaModel"]=id,["alphaModelSha256"]=AlphaModel.Hash(id)};
            Check(AlphaModel.Summary(row).Contains("尚无推理回执"),"请求不等于推理");
            row["alphaModelLoaded"]=false;row["model"]="AlphaArk 待加载";
            Check(AlphaModel.Summary(row).StartsWith("已请求 "+AlphaModel.Name(id)),"加载等待不能显示为已使用");
            row["alphaModelLoaded"]=true;row["model"]=AlphaModel.Name(id);
            Check(AlphaModel.Summary(row)=="已使用 "+AlphaModel.Name(id),"首次推理后显示实际底模");
            row["unverified"]=true;
            Check(AlphaModel.Summary(row).Contains("待核对"),"未核实记录不显示为已使用");
            row.Remove("unverified");
            foreach(var other in AlphaModel.Choices.Where(other=>other!=id)){
                Check(!AlphaModel.MatchesReport(row,other),"不能接受另一版本的推理回执");
                row["alphaModelSha256"]=AlphaModel.Hash(other);
                Check(AlphaModel.Summary(row).Contains("待核对"),"模型与摘要不符");
                row["alphaModelSha256"]=AlphaModel.Hash(id);
            }
            row["model"]="other";Check(AlphaModel.Summary(row).Contains("待核对"),"推理身份冲突");
            row["model"]=AlphaModel.Name(id);row["alphaModelLoaded"]="true";
            Check(!AlphaModel.MatchesReport(row,id),"不能把文字当作推理回执");
            row["alphaModelLoaded"]=null;
            Check(!AlphaModel.MatchesReport(row,id),"不能把空值当作推理回执");
        }
        foreach(var bad in new[]{"bad-id","wrong-hash","missing-id","missing-hash"}){
            var invalid=plan.DeepClone().AsObject();
            if(bad!="missing-id")invalid["alphaModel"]=bad=="bad-id"?"../other":AlphaModel.Default;
            if(bad!="missing-hash")invalid["alphaModelSha256"]=AlphaModel.Hash(bad=="wrong-hash"?AlphaModel.Previous:AlphaModel.Default);
            try{control.BriefingRequest(invalid);}catch(InvalidOperationException){continue;}
            throw new Exception("未拒绝错误模型 "+bad);
        }
        Check(Val(opening,"start")=="jointBriefing"&&Val(opening,"style")=="leithanien"&&Val(opening,"mode")=="joint"
              &&Val(opening,"device")=="adb"&&Val(opening,"token")=="127.0.0.1:16384"
              &&new[]{"modeId","round","commander","stageId"}.All(k=>opening[k]==null)
              &&!Flag(opening,"allowPivot")&&!Flag(opening,"preferReward")&&!Flag(opening,"boardEvidence"),"独立联合请求");
        plan["boardEvidence"]=true;
        Check(Flag(control.BriefingRequest(plan),"boardEvidence"),"保存本局棋位小图");
        plan.Remove("boardEvidence");
        plan["style"]="xiexu";
        Check(Val(control.BriefingRequest(plan),"style")=="xiexu","沿用已选流派");
        var standard=Strategy.StandardChoices(pool,styles).Select(s=>Val(s,"id")).ToArray();
        Check(standard.Length==10,"标准模拟可选十个流派");
        foreach(var item in styles.OfType<JsonObject>().Where(s=>Val(s,"status")=="rules")){
            var id=Val(item,"id");
            bool restricted=id is "court" or "assist" or "victoria";
            Check(standard.Contains(id)!=restricted,"标准模拟过滤必需灵巧 "+id);
            var prewarm=plan.DeepClone().AsObject();prewarm["style"]=id;
            try{
                var queued=control.BriefingRequest(prewarm);
                Check(!restricted&&Val(queued,"style")==id,"预热首选流派 "+id);
            }catch(InvalidOperationException ex){
                Check(restricted&&ex.Message.Contains("禁用「灵巧」"),"预热拒绝必需灵巧 "+id);
            }
            if(!Equipped)continue;
            foreach(var dev in new[]{"adb","pc"})
            foreach(var mode in new[]{"mode_multi_funny","mode_multi_normal","mode_multi_hard","mode_multi_abyss"}){
                var token=dev=="adb"?Controller.JointToken:"12345:23456";
                var match=new JsonObject{["device"]=dev,["token"]=token,["mode"]="joint",["modeId"]=mode,
                    ["round"]=2,["ready"]=true,["commander"]=Val(item,"commander")};
                if(dev=="pc")match["clockSeconds"]=20;
                var askDirect=new JsonObject{["device"]=dev,["token"]=token,["style"]=id,["mode"]="joint",
                    ["confirm"]=true,["modeId"]="mode_multi_normal"};
                var disallowed=mode=="mode_multi_funny"&&restricted;
                try{
                    var accepted=control.SessionRequest(askDirect,item,match,200);
                    Check(!disallowed&&Val(accepted,"modeId")==mode&&Val(accepted,"style")==id,"整备使用已核实模式 "+mode+id);
                }catch(InvalidOperationException ex){
                    Check(disallowed&&ex.Message.Contains("禁用「灵巧」"),"整备拒绝必需灵巧 "+dev+id);
                }
            }
        }
        foreach(var bad in new JsonObject {["device"]="pc",["token"]="127.0.0.1:16416",["mode"]="solo",
            ["style"]="meter",["round"]=1,["modeId"]="mode_multi_normal",["stageId"]="old",["commander"]="old",
            ["confirm"]=false,["squad10"]=true}){
            var invalid=plan.DeepClone().AsObject();invalid[bad.Key]=bad.Value!.DeepClone();
            try{control.BriefingRequest(invalid);}catch(InvalidOperationException){continue;}
            throw new Exception("联合请求应当拒绝 "+bad.Key);
        }
        port="16416";Buttons();Check(WaitJoint.Visibility==Visibility.Collapsed,"其他 MuMu 端口");
        port="16384";info["mode"]="solo";Buttons();Check(WaitJoint.Visibility==Visibility.Collapsed,"独立局不显示联合预热");
        Reset();
        Check(VersionLabel.Text==Program.Version&&PlainLog().Contains(Program.BuildId(packageRoot)),"版本与构建编号");
        Check(Program.BuildId(Path.Combine(packageRoot,"packs","0123456789ABCDEF"))=="0123456789ABCDEF","识别单文件包");
        Check(Program.SameClient(@"C:\one\ArkAuto.exe",@"c:\One\ArkAuto.exe")&&
              !Program.SameClient(@"C:\one\ArkAuto.exe",@"C:\two\ArkAuto.exe")&&
              !Program.SameClient(null,null),"同版本唤醒与跨包提示");
        Check(!System.AppDomain.CurrentDomain.GetAssemblies().Any(a=>a.GetName().Name?.Contains("WebView")==true),"仅原生依赖");
        var first=Process.GetCurrentProcess();
        await Task.Delay(400);
        first.Refresh();
        var basePrivate=first.PrivateMemorySize64/1048576.0;
        var before=first.TotalProcessorTime;
        await Task.Delay(1600);
        first.Refresh();
        var idleProcessorMs=(first.TotalProcessorTime-before).TotalMilliseconds;
        await Shot("home");
        Check(After.SelectedIndex==0&&PlainLog().Contains("整备页"),"初次启动默认无动作");
        void AcceptModal() => Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
            var dialog=OwnedWindows.OfType<Window>().Single();dialog.DialogResult=true;
        }));
        AcceptModal();Check(ConfirmJoint(false)=="leithanien"&&!squad10,"标准模拟预热不启用专项");
        Check(alphaModel==AlphaModel.Default,"默认预热确认");
        RecordAlpha(opening,alphaModel);
        foreach(var id in new[]{AlphaModel.Previous,AlphaModel.Legacy}){
            _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
                var dialog=OwnedWindows.OfType<Window>().Single();
                var consent=Elements<CheckBox>(dialog).Single(c=>c.Name=="CaptureAfterSupply");
                consent.IsChecked=true;
                CheckChoice(dialog,id,id==AlphaModel.Previous?"alpha-briefing":"alpha-briefing-legacy");
                Check(consent.IsChecked==false,"预热切换模型后重新授权");
                dialog.DialogResult=true;
            }));
            Check(ConfirmJoint(false)=="leithanien"&&alphaModel==id&&!captureAfterSupply,"可选旧版预热");
            var alternate=plan.DeepClone().AsObject();
            alternate["style"]="leithanien";
            alternate["alphaModel"]=alphaModel;alternate["alphaModelSha256"]=AlphaModel.Hash(alphaModel);
            RecordAlpha(control.BriefingRequest(alternate),id);
        }
        int squad10Requests=0,allianceRequests=0,reverseRequests=0,attachDialogs=0;
        if(Equipped){
            var originalLocks=db["locks"]?.DeepClone();
            void Prepare(int round){
                Devices.SelectedIndex=0;target=Controller.JointToken;selection="leithanien";
                var locks=new JsonObject{["adb"]=false,["adbVersion"]=null};
                db["locks"]=locks.DeepClone();
                live=new JsonObject{["ok"]=true,["source"]="adb",["device"]="adb",["token"]=target,
                    ["mode"]="joint",["modeId"]="mode_multi_funny",["stageId"]="act3autochess_m01",
                    ["commander"]="band_jesica",["scene"]="preparation",["ready"]=true,["round"]=round,["locks"]=locks};
                control.SetSmokePreparation(live);
                info=Strategy.Combine(null,live,Environment.TickCount64);
                RefreshPlan();
            }
            void InspectCapture(string action){
                _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
                    var dialog=OwnedWindows.OfType<Window>().Single();
                    var sampleBox=Elements<CheckBox>(dialog).SingleOrDefault(c=>c.Name=="CaptureAfterSupply");
                    Check(!captureAfterSupply,"重新确认不沿用整备采样许可");
                    if(action=="late"){
                        Check(sampleBox==null,"第 9 轮不提供补给采样");
                    }else{
                        Check(sampleBox is {IsChecked:false,IsEnabled:true},"整备采样默认关闭");
                        Check(PageText(dialog).Any(t=>t.Contains("第 3、9 轮")),"显示标准补给轮次");
                        sampleBox!.IsChecked=true;
                        if(action=="model"){
                            CheckChoice(dialog,AlphaModel.Previous);
                            Check(sampleBox.IsChecked==false,"接管切换模型后重新授权");
                            foreach(var name in new[]{"Alpha030","Alpha040","Alpha032"}){
                                sampleBox.IsChecked=true;
                                Elements<RadioButton>(dialog).Single(c=>c.Name==name).IsChecked=true;
                                Check(sampleBox.IsChecked==false,"在任意版本间切换都清除采样许可");
                            }
                        }
                        if(action=="switch"){
                            var list=Elements<ComboBox>(dialog).Single();
                            var chosen=list.SelectedItem;
                            list.SelectedItem=list.Items.OfType<ComboBoxItem>().First(c=>c!=chosen);
                            list.SelectedItem=chosen;
                            Check(sampleBox.IsChecked==false,"切换再切回流派须重新授权");
                        }
                        if(action=="changed")live!["round"]=4;
                        if(action=="enable")DialogShot(dialog,"attach-supply");
                    }
                    attachDialogs++;
                    dialog.DialogResult=action!="cancel";
                }));
            }
            try{
                Prepare(3);InspectCapture("enable");
                Check(Confirm(false)=="leithanien"&&captureAfterSupply&&squad10==control.Squad10Ready,
                    "手选杰西卡后可同时选择整备采样和可用的 squad-10");
                InspectCapture("switch");
                Check(Confirm(false)=="leithanien"&&!captureAfterSupply,"切换后普通接管可用");
                InspectCapture("model");
                Check(Confirm(false)=="leithanien"&&!captureAfterSupply&&alphaModel==AlphaModel.Previous,
                    "切换基础模型后采样关闭");
                InspectCapture("cancel");
                Check(Confirm(false)==null&&!captureAfterSupply,"取消整备授权");
                InspectCapture("changed");
                Check(Confirm(false)==null&&!captureAfterSupply,"确认期间轮次变化不启动");
                Prepare(9);InspectCapture("late");
                Check(Confirm(false)=="leithanien"&&!captureAfterSupply,"第 9 轮保留普通接管");
            }finally{
                control.SetSmokePreparation(null);
                db["locks"]=originalLocks;selection="auto";Reset();
            }
        }
        if(control.AllianceReady){
            Check(control.AllianceRows.Count==13&&control.AllianceRows.OfType<JsonObject>().Select(r=>Val(r,"id"))
                .ToHashSet().SetEquals(styles.OfType<JsonObject>().Where(s=>Val(s,"status")=="rules").Select(s=>Val(s,"id"))),"13 流派验证报告完整");
            foreach(string dev in new[]{"adb","pc"}){
                Devices.SelectedIndex=dev=="adb"?0:1;
                target=dev=="adb"?Controller.JointToken:"12345:23456";
                selection="sargon";
                live=new JsonObject{["mode"]="joint",["modeId"]="mode_multi_abyss",["round"]=2,
                    ["commander"]="band_bonus",["device"]=dev,["token"]=target,["ready"]=true,["stageId"]="act3autochess_m12"};
                if(dev=="pc")live["clockSeconds"]=20;
                info=Strategy.Combine(null,live,Environment.TickCount64);
                RefreshPlan();
                _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
                    var dialog=OwnedWindows.OfType<Window>().Single();
                    var toggle=Elements<CheckBox>(dialog).Single(c=>c.Name=="Alliance13");
                    Check(!Elements<CheckBox>(dialog).Any(c=>c.Name=="Reverse"),"联合模拟不显示自动倒转");
                    Check(toggle.IsEnabled&&toggle.IsChecked==true,"流派试评开关");
                    Check(Elements<ComboBox>(dialog).Single().Items.Count==13,"终极模拟 13 流派");
                    if(dev=="adb")DialogShot(dialog,"alliance13-sargon");
                    dialog.DialogResult=true;
                }));
                Check(Confirm(false)==selection&&alliance13&&!squad10,"终极模拟流派试评独立于 squad-10");
                foreach(var item in styles.OfType<JsonObject>().Where(s=>Val(s,"status")=="rules")){
                    var previewAsk=new JsonObject{["mode"]="joint",["token"]=target,["device"]=dev,["confirm"]=true,
                        ["style"]=Val(item,"id"),["alliance13"]=true};
                    var previewReq=control.SessionRequest(previewAsk,item,live,500);
                    Check(Flag(previewReq,"alliance13")&&previewReq["squad10"]==null&&Val(previewReq,"style")==Val(item,"id"),"绑定试评请求");
                    allianceRequests++;
                    foreach(var key in new[]{"modeId","commander","stageId","ready","replay"}){
                        var invalid=live.DeepClone().AsObject();
                        if(key is "ready" or "replay")invalid[key]=key=="replay";
                        else invalid[key]="";
                        try{control.SessionRequest(previewAsk,item,invalid,500);}
                        catch(InvalidOperationException){continue;}
                        throw new Exception("试评应拒绝 "+key);
                    }
                }
                _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
                    var dialog=OwnedWindows.OfType<Window>().Single();
                    Elements<CheckBox>(dialog).Single(c=>c.Name=="Alliance13").IsChecked=false;
                    dialog.DialogResult=true;
                }));
                Check(Confirm(false)==selection&&!alliance13&&!squad10,"可关闭流派试评");
            }
            Devices.SelectedIndex=0;selection="auto";Reset();
        }
        if(Equipped){
            foreach(var dev in new[]{"adb","pc"}){
                Devices.SelectedIndex=dev=="adb"?0:1;
                target=dev=="adb"?Controller.JointToken:"12345:23456";
                selection="leithanien";
                live=new JsonObject{["mode"]="joint",["modeId"]="mode_multi_funny",["round"]=3,["commander"]="band_jesica",
                    ["device"]=dev,["token"]=target,["ready"]=true,["stageId"]="act3autochess_m01"};
                if(dev=="pc")live["clockSeconds"]=20;
                info=Strategy.Combine(null,live,Environment.TickCount64);
                RefreshPlan();
                _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
                    var dialog=OwnedWindows.OfType<Window>().Single();
                    var toggle=Elements<CheckBox>(dialog).Single(c=>c.Name=="Squad10");
                    if(toggle.IsChecked==true){
                        toggle.IsChecked=false;
                        toggle.RaiseEvent(new RoutedEventArgs(CheckBox.ClickEvent));
                    }
                    CheckChoice(dialog,dev=="adb"?AlphaModel.Previous:AlphaModel.Default,"alpha-base-"+dev);
                    dialog.DialogResult=true;
                }));
                Check(Confirm(false)==selection&&!squad10&&!alliance13,"独立选择底模 "+dev);
                var p=new JsonObject{["mode"]="joint",["device"]=dev,["token"]=target,["confirm"]=true,["style"]=selection,
                    ["alphaModel"]=alphaModel,["alphaModelSha256"]=AlphaModel.Hash(alphaModel)};
                var boundBase=control.SessionRequest(p,FindStyle(selection),live,500);
                if(dev=="pc"){
                    var timed=boundBase.DeepClone().AsObject();
                    Controller.BindPcTime(timed, live, 123000, 137999);
                    Check(timed["pcProbeTick"]!.GetValue<long>()==123000&&timed["pcProbeSeconds"]!.GetValue<int>()==20
                          &&Controller.GetTickCount64()>0,"传递最初 PC 读秒和系统时钟");
                    foreach(var now in new long[]{122999,138000,138001}){
                        bool blocked=false;
                        try { Controller.BindPcTime(timed, live, 123000, now); }
                        catch(InvalidOperationException){blocked=true;}
                        Check(blocked,"控制进程启动前复核剩余时间");
                    }
                    foreach(var age in new long[]{14999,15000,15001,60000}){
                        try{
                            control.SessionRequest(p,FindStyle(selection),live,age);
                            Check(age<15000,"确认窗口耗尽整备时间后不允许启动");
                        }catch(InvalidOperationException ex){
                            Check(age>=15000&&ex.Message.Contains("未启动接管"),"PC 读秒随确认时间失效");
                        }
                    }
                    var badClock=live.DeepClone().AsObject();
                    badClock.Remove("clockSeconds");
                    Check(Controller.PcClockIssue(badClock,0)=="unreadable","缺少 PC 读秒");
                    foreach(JsonNode? value in new JsonNode?[]{null,true,"15",0,5,216,-1}){
                        badClock["clockSeconds"]=value;
                        Check(Controller.PcClockIssue(badClock,0)!=null,"拒绝无效或不足的 PC 读秒");
                    }
                    badClock["clockSeconds"]=20;
                    badClock["clockWarning"]="unreadable";
                    Check(Controller.PcClockIssue(badClock,0)=="unreadable","不能用数字覆盖冲突提示");
                }
                RecordAlpha(boundBase,dev=="adb"?AlphaModel.Previous:AlphaModel.Default);
                CheckOtherModels(p,alphaModel);
            }
            Devices.SelectedIndex=0;selection="auto";Reset();
        }
        if(control.Squad10Ready){
            Check(Caption.Text.Contains("squad-10")&&Title.Contains("squad-10"),"实机接入版标识");
            foreach(var (mode,style,band) in new[]{("mode_multi_funny","leithanien","band_jesica"),
                                                   ("mode_multi_normal","court","band_bonus")})
            foreach(var dev in new[]{"adb","pc"}){
                Devices.SelectedIndex=dev=="adb"?0:1;
                target=dev=="adb"?Controller.JointToken:"12345:23456";
                selection=style;
                live=new JsonObject{["mode"]="joint",["modeId"]=mode,["round"]=3,["commander"]=band,
                    ["device"]=dev,["token"]=target,["ready"]=true,["stageId"]="act3autochess_m01"};
                if(dev=="pc")live["clockSeconds"]=20;
                info=Strategy.Combine(null,live,Environment.TickCount64);
                RefreshPlan();
                Check(Allowed(Current),"专项流派可选 "+style);
                bool visible=false,disabled=false;
                var chosenModel=dev=="adb"?AlphaModel.Default:style=="leithanien"?AlphaModel.Previous:AlphaModel.Legacy;
                _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
                    var dialog=OwnedWindows.OfType<Window>().Single();
                    var toggle=Elements<CheckBox>(dialog).Single(c=>c.Name=="Squad10");
                    var list=Elements<ComboBox>(dialog).Single();
                    Check(PageText(dialog).Contains(Strategy.StandardHint)==(mode=="mode_multi_funny"),"按整备模式提示灵巧限制");
                    visible=toggle.IsEnabled&&toggle.IsChecked==true;
                    if(visible&&dev=="adb")DialogShot(dialog,"squad10-"+style);
                    Check(PageText(dialog).Any(t=>t.Contains("AlphaArk 0.4.0")&&t.Contains("尚未通过实机验收")),
                        "新底模组合提示");
                    CheckChoice(dialog,chosenModel,style=="leithanien"?"alpha-"+dev:null);
                    Check(PageText(dialog).Any(t=>t.Contains(AlphaModel.Name(chosenModel))&&
                          t.Contains("尚未通过实机验收")),"专项提示跟随选定模型");
                    var chosen=list.SelectedItem;
                    list.SelectedItem=list.Items.OfType<ComboBoxItem>().First(c=>c!=chosen);
                    disabled=!toggle.IsEnabled&&toggle.IsChecked==false;
                    list.SelectedItem=chosen;
                    dialog.DialogResult=true;
                }));
                Check(Confirm(false)==style&&visible&&disabled&&squad10,"切换流派复核专项 "+dev+" "+style);
                var askSquad=new JsonObject{["mode"]="joint",["token"]=target,["device"]=dev,["confirm"]=true,
                    ["style"]=style,["squad10"]=squad10,["alphaModel"]=alphaModel,["alphaModelSha256"]=AlphaModel.Hash(alphaModel)};
                var request=control.SessionRequest(askSquad,FindStyle(style),live,500);
                RecordAlpha(request,chosenModel);
                Check(Flag(request,"squad10")&&Val(request,"commander")==band&&Val(request,"modeId")==mode,
                      "专项绑定已读取的对局");
                squad10Requests++;
                foreach(var key in new[]{"modeId","commander","ready","replay"}){
                    var wrong=live.DeepClone().AsObject();
                    if(key=="ready"||key=="replay")wrong[key]=key=="replay";
                    else wrong[key]="other";
                    try{control.SessionRequest(askSquad,FindStyle(style),wrong,500);}
                    catch(InvalidOperationException){continue;}
                    throw new Exception("专项应拒绝 "+key);
                }
                _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
                    var dialog=OwnedWindows.OfType<Window>().Single();
                    Elements<CheckBox>(dialog).Single(c=>c.Name=="Squad10").IsChecked=false;
                    dialog.DialogResult=true;
                }));
                Check(Confirm(false)==style&&!squad10,"允许仅使用底模");
                askSquad["squad10"]=false;
                Check(control.SessionRequest(askSquad,FindStyle(style),live,500)["squad10"]==null,"关闭专项后不写入请求");
            }
            Devices.SelectedIndex=0;selection="auto";Reset();
        }
        ToggleTheme(ThemeButton,new RoutedEventArgs());await Shot("dark");
        Check(dark&&selection=="auto","夜间外观");
        ToggleTheme(ThemeButton,new RoutedEventArgs());
        After.SelectedIndex=1;Check(Val(prefs,"after")=="1","收尾选择");After.SelectedIndex=0;
        Devices.SelectedIndex=1;Check(Device=="pc"&&WaitJoint.Visibility==Visibility.Collapsed,"PC 选择");
        Go("library");await Shot("library");
        var libraryText=PageText(Other).ToArray();
        if(control.AllianceReady)Check(libraryText.Any(t=>t.Contains("局离线对照"))&&libraryText.Any(t=>t.Contains("成型通关")),"流派库显示双策略对照");
        Check(libraryText.Contains("单人 N20 离线候选")&&libraryText.Contains(LivePolicy),"流派详情区分离线与实机");
        var libraryList=Elements<ListBox>(Other).Single();
        libraryList.SelectedItem=libraryList.Items.OfType<ListBoxItem>().Single(x=>Id(x.Tag as JsonObject)=="meter");
        libraryList.ScrollIntoView(libraryList.SelectedItem);
        await Shot("reverse-library");
        Check(PageText(Other).Any(t=>t.Contains(ReverseTitle))&&PageText(Other).Any(t=>t.Contains(ReverseRule))
            &&!PageText(Other).Any(t=>t.Contains("循环操作尚未接入")),
            "流派库说明独立模拟倒转入口");
        Elements<Button>(Other).Single(b=>b.Name=="ReverseHome").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Check(page=="home"&&selection=="auto"&&live==null&&!running,"倒转入口保留原流派且不连接设备");
        Go("records");await Shot("records");
        LoadReplay(0);
        Check(Replay&&Current!=null&&HasEvidence&&StartText.Text=="退出回放"&&!Observe.IsEnabled&&!Launch.IsEnabled&&
              WaitJoint.Visibility==Visibility.Collapsed,"历史回放不可接管");
        await Shot("replay");
        void CancelModal() => Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
            var dialog=OwnedWindows.OfType<Window>().Single();dialog.DialogResult=false;
        }));
        CancelModal();Check(Confirm(true)==null,"确认框取消");
        CancelModal();EditBonds(this,new RoutedEventArgs());
        LoadReplay(1);Check(Val(info,"modeId")=="mode_single_17","N17");
        live=new JsonObject{["mode"]="solo",["device"]="pc",["modeId"]="mode_single_17",["round"]=1,["ready"]=true};
        _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
            var dialog=OwnedWindows.OfType<Window>().Single();
            Check(!Elements<CheckBox>(dialog).Any(c=>c.Name=="Reverse"),"回放不开放倒转");
            dialog.DialogResult=false;
        }));
        Check(Confirm(true)==null&&!preferReward&&!allowPivot&&!reverse,"单人试验选项默认关闭");
        Reset();Check(live==null&&info.Count==0,"清空");
        if(Equipped){
            foreach(string dev in new[]{"adb","pc"}){
                Devices.SelectedIndex=dev=="adb"?0:1;
                target=dev=="adb"?Controller.JointToken:"12345:23456";
                selection="court";
                live=new JsonObject{["mode"]="solo",["modeId"]="mode_single_17",["round"]=1,
                    ["commander"]="band_bonus",["device"]=dev,["token"]=target,["ready"]=true,["stageId"]="act3autochess_m01"};
                info=Strategy.Combine(null,live,Environment.TickCount64);
                RefreshPlan();
                _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
                    var dialog=OwnedWindows.OfType<Window>().Single();
                    CheckChoice(dialog,dev=="adb"?AlphaModel.Previous:AlphaModel.Default,dev=="adb"?"alpha-solo":null);
                    CheckBox Get(string name)=>Elements<CheckBox>(dialog).Single(c=>c.Name==name);
                    var flip=Get("Reverse");var free=Get("PreferReward");var pivot=Get("AllowPivot");
                    Check(flip.IsEnabled&&flip.IsChecked==false,"倒转不跨局启用");
                    free.IsChecked=pivot.IsChecked=true;
                    flip.IsChecked=true;
                    Check(!free.IsEnabled&&!pivot.IsEnabled&&!allowPivot&&!preferReward,"关闭冲突的经济试验");
                    flip.IsChecked=false;
                    Check(free.IsEnabled&&pivot.IsEnabled&&!allowPivot&&!preferReward,"取消倒转后允许重新选择");
                    flip.IsChecked=true;
                    _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
                        Check(PageText(dialog).Any(t=>t.Contains(ReverseRule)),"倒转明确告知起步金和刷新上限");
                        if(dev=="adb")DialogShot(dialog,"reverse-solo");
                        dialog.DialogResult=true;
                    }));
                }));
                Check(Confirm(false)==selection&&reverse&&!allowPivot&&!preferReward,"本局倒转保留战斗流派");
                var soloAsk=new JsonObject{["mode"]="solo",["token"]=target,["device"]=dev,["confirm"]=true,
                    ["style"]=selection,["reverse"]=true,["alphaModel"]=alphaModel,["alphaModelSha256"]=AlphaModel.Hash(alphaModel)};
                RecordAlpha(control.SessionRequest(soloAsk,FindStyle(selection),live,500),
                            dev=="adb"?AlphaModel.Previous:AlphaModel.Default);
                foreach(var item in styles.OfType<JsonObject>().Where(s=>Val(s,"status")=="rules")){
                    soloAsk["style"]=Val(item,"id");
                    var bound=control.SessionRequest(soloAsk,item,live,500);
                    Check(Flag(bound,"reverse")&&!Flag(bound,"preferReward")&&!Flag(bound,"allowPivot")
                         &&Val(bound,"style")==Val(item,"id"),"倒转绑定原有流派");
                    reverseRequests++;
                }
                soloAsk["style"]=selection;
                foreach(string key in new[]{"preferReward","allowPivot","replay","guidance","joint","below","above","ready"}){
                    var options=soloAsk.DeepClone().AsObject();var match=live.DeepClone().AsObject();
                    if(key is "preferReward" or "allowPivot")options[key]=true;
                    else if(key=="joint"){options["mode"]="joint";match["mode"]="joint";match["modeId"]="mode_multi_abyss";}
                    else if(key is "below" or "above")match["modeId"]=key=="below"?"mode_single_9":"mode_single_21";
                    else match[key]=key!="ready";
                    try {control.SessionRequest(options,FindStyle(selection),match,500);}
                    catch(InvalidOperationException){continue;}
                    throw new Exception("倒转应拒绝 "+key);
                }
                CancelModal();Check(Confirm(false)==null&&!reverse,"取消不沿用倒转");
                soloAsk["reverse"]=false;
                Check(control.SessionRequest(soloAsk,FindStyle(selection),live,500)["reverse"]==null,"默认请求不附带倒转");
                CheckOtherModels(soloAsk,Val(soloAsk,"alphaModel"));
                selection="auto";Reset();
            }
            Check(reverseRequests==26&&prefs["reverse"]==null,"倒转未写入偏好");
            var metric=new JsonObject{["mode"]="solo",["reverseTrades"]=2,["reverseSummary"]="已核对资金"};
            Check(ReverseMetrics(metric).Contains("2 次买卖")&&ReverseMetrics(metric).Contains("已核对资金"),"倒转运行记录");
        }
        Devices.SelectedIndex=0;
        var training=new JsonObject{["modeId"]="mode_training_2",["mode"]="training",["round"]=1,
            ["message"]="入门协议第 1 回合 · 部署干员",
            ["guidance"]=new JsonObject{["phase"]="preparation",["label"]="整备引导",["guide"]="deploy"}};
        info=training.DeepClone().AsObject();RefreshPlan();
        Check(Guided&&StartText.Text=="重新读取"&&Observe.IsEnabled&&!CanWaitJoint&&
              PlanPanel.Visibility==Visibility.Collapsed&&GuidePanel.Visibility==Visibility.Visible&&
              AdjustBonds.Visibility==Visibility.Collapsed&&CoreLine.Text.Contains("整备区"),"训练界面只读");
        await Shot("training-guide");
        var purchase=training.DeepClone().AsObject();
        purchase["guidance"]!["cue"]="review_purchase";
        purchase["guidance"]!["guide"]="shop";
        purchase["message"]="入门协议第 1 回合 · 调度中心";
        info=purchase;RefreshPlan();
        Check(StartText.Text=="重新读取"&&CoreLine.Text.Contains("确认购买")&&!CoreLine.Text.Contains("拜松")
              &&!CanWaitJoint,"单帧不推断被遮住的卡名");
        await Shot("training-purchase");
        var intro=new JsonObject {["device"]="adb",["token"]=Controller.JointToken,["source"]="adb",
            ["scene"]="trainingGuide",["mode"]="training",["modeId"]="mode_training_2",
            ["ok"]=true,["ready"]=false,["message"]="入门协议引导 · 确认本局信息",
            ["guidance"]=new JsonObject {["label"]="确认本局信息",["phase"]="briefing",["guide"]="briefing",
                ["cue"]="briefing_ready",["entry"]="briefing_ready"}};
        var ask=new JsonObject {["device"]="adb",["token"]=Controller.JointToken,["mode"]="training",["confirm"]=true};
        var req=Controller.LessonRequest(ask,intro,1200);
        Check(Val(req,"start")=="trainingLesson"&&Val(req,"entry")=="briefing_ready"&&req["style"]==null&&
              Flag(req,"firstDeployment")&&!Flag(req,"lessonEvidence"),"训练任务独立，部署截图默认关闭");
        var withFrames=ask.DeepClone().AsObject();
        withFrames["lessonEvidence"]=true;
        Check(Flag(Controller.LessonRequest(withFrames,intro,400),"lessonEvidence"),"本次辅助单独启用截图");
        var deployStart=intro.DeepClone().AsObject();
        deployStart["round"]=1;
        deployStart["scene"]="trainingHud";
        deployStart["guidance"]=new JsonObject {["phase"]="preparation",["entry"]="deploy",["label"]="首次部署",
            ["guide"]="deploy",["milestone"]="deploy_prompt"};
        Check(Val(Controller.LessonRequest(ask,deployStart,50),"entry")=="deploy","允许从部署引导核对");
        foreach(var bad in new[]{"wrongRound","old","explanation","missing"}){
            var invalid=deployStart.DeepClone().AsObject();
            if(bad=="wrongRound")invalid["round"]=2;
            if(bad=="old")invalid["guidance"]!["milestone"]="deployed_bonds";
            if(bad=="explanation")invalid["scene"]="trainingGuide";
            if(bad=="missing")invalid["guidance"]!["guide"]=null;
            Check(!Controller.LessonAvailable(invalid),"拒绝不完整部署引导 "+bad);
        }
        foreach(var fault in new[]{"stale","unconfirmed","pc","other","history","joint","image","spoof"}){
            var prompt=ask.DeepClone().AsObject();
            var data=intro.DeepClone().AsObject();
            if(fault=="unconfirmed")prompt["confirm"]=false;
            if(fault=="pc")data["device"]="pc";
            if(fault=="other")data["token"]="127.0.0.1:16416";
            if(fault=="history")data["replay"]=true;
            if(fault=="joint")data["modeId"]="mode_multi_funny";
            if(fault=="image")data["source"]="image";
            if(fault=="spoof")prompt["entry"]="purchase_bison";
            try{Controller.LessonRequest(prompt,data,fault=="stale"?60001:0);}
            catch(InvalidOperationException){continue;}
            throw new InvalidOperationException("引导请求未拦截 "+fault);
        }
        if(Equipped){
            target=Controller.JointToken;
            info=Strategy.Combine(null,intro,Environment.TickCount64);
            RefreshPlan();
            Check(CanLesson&&StartText.Text=="辅助入门"&&!CanWaitJoint&&Observe.IsEnabled,"仅入门协议辅助");
            _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
                var dialog=OwnedWindows.OfType<Window>().Single();
                var opt=Elements<CheckBox>(dialog).Single(c=>c.Name=="LessonEvidence");
                Check(opt.IsChecked==false&&!lessonEvidence,"部署截图默认关闭");
                opt.IsChecked=true;
                dialog.DialogResult=false;
            }));
            Check(!ConfirmLesson(true)&&!lessonEvidence,"取消入门辅助不留截图选择");
            LampState("可辅助");
            await Shot("lesson-start");
            lessonActive=running=true;
            RenderLessonStatus(new(){["message"]="正在复核当前画面",["pages"]=2,["controls"]=1},true);
            Check(StartText.Text=="停止辅助"&&CoreLine.Text.Contains("游戏操作 1 次"),"入门辅助可停止");
            RenderLessonStatus(new(){["message"]="已确认购买拜松，请按引导手动部署",["handoff"]="deployment",
                ["pages"]=17,["controls"]=7,["state"]="stopped"},false);
            Check(!running&&!CanLesson&&StartText.Text=="重新读取"&&Status.Text=="请部署"&&
                  Val(info["guidance"],"phase")=="preparation"&&MatchMode.Text.Contains("第 1 回合")&&
                  GuidePanel.Children.OfType<TextBlock>().Any(t=>t.Text.Contains("整备操作")&&t.FontWeight!=FontWeights.Normal)
                  &&Caption.Text.Contains("入门引导"),"部署阶段高亮，交还操作不自动续接");
            await Shot("lesson-handoff");
            RenderLessonStatus(new(){["message"]="缺少第二张部署后画面。请手动核对",
                ["pendingLesson"]="deploy",["handoff"]="inspectDeployment",["pages"]=17,["controls"]=7},false);
            Check(!CanLesson&&!running&&Status.Text=="待核对"&&CoreLine.Text.Contains("未确认")&&
                  StartText.Text=="重新读取","部署未确认时交还操作");
            await Shot("lesson-deployment");
            RenderLessonStatus(new(){["message"]="请接手后续引导",["handoff"]="deployed",["pages"]=17,["controls"]=8},false);
            Check(!CanLesson&&!running&&Status.Text=="请接手"&&Brief.Text.Contains("向右")&&
                  CoreLine.Text.Contains("游戏操作 8 次"),"部署完成后不继续操作");
            RenderLessonStatus(new(){["message"]="第 2 回合刷新商店，请手动接手。",["handoff"]="deployed",
                ["lessonFollow"]=new JsonObject{["round"]=2,["phase"]="refresh",["status"]="round2",
                    ["economy"]=JsonNode.Parse("""
                    {"modeId":"mode_training_2","round":2,"phase":"refresh","level":1,"funds":9,"cost":1,
                     "slots":[{"sold":false,"name":"维式重锤","price":1},{"sold":false,"name":"艾丝黛尔","price":2},
                              {"sold":false,"name":"慕斯","price":2},{"sold":false,"name":"角峰","price":2}]}
                    """)},
                ["round"]=2,["pages"]=17,["controls"]=8},false);
            Check(!CanLesson&&!running&&Brief.Text.Contains("刷新商店")&&MatchMode.Text.Contains("第 2 回合")
                  &&StartText.Text=="重新读取","部署后的第二回合只显示提示");
            Check(GuidePanel.Children.OfType<System.Windows.Controls.DockPanel>().Count()==4,"入门商店共四格");
            await Shot("lesson-second");
            RenderLessonStatus(new(){["message"]="请手动核实",["handoff"]="deployed",
                ["lessonFollow"]=new JsonObject{["status"]="timeout",["phase"]="upgrade"}},false);
            Check(!CanLesson&&!running&&info["round"]==null&&!Brief.Text.Contains("升级"),"未确认的第二回合不可续接");
            Check(!GuidePanel.Children.OfType<System.Windows.Controls.DockPanel>().Any(),"不沿用上一帧的商店");
        }
        ShowSnapshot(intro);
        Check(!CanLesson&&Replay&&StartText.Text=="退出回放","训练截图无法启动");
        ShowSnapshot(training);
        Check(Guided&&Replay&&!Observe.IsEnabled&&!CanWaitJoint&&StartText.Text=="退出回放"&&
              live==null&&!Flag(info,"ready"),"导入截图不接管");
        ShowSnapshot(new JsonObject{["guidance"]=new JsonObject{["phase"]="exitPrompt",["label"]="退出确认"}});
        Check(!CanWaitJoint&&Brief.Text=="退出确认"&&StartText.Text=="退出回放","退出确认不作为开局");
        Reset();Check(!Guided&&PlanPanel.Visibility==Visibility.Visible&&GuidePanel.Visibility==Visibility.Collapsed&&
            AdjustBonds.Visibility==Visibility.Visible&&CanWaitJoint,"还原普通接管入口");
        Devices.SelectedIndex=0;Plans.SelectedIndex=2;Check(selection=="xiexu","二本谢叙");
        _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
            var dialog=OwnedWindows.OfType<Window>().Single();
            var opt=Elements<CheckBox>(dialog).Single(c=>c.Name=="BoardEvidence");
            Check(PageText(dialog).Any(t=>t.StartsWith(Strategy.StandardHint,StringComparison.Ordinal))&&Elements<ComboBox>(dialog).Single().Items.Count==10,
                  "预热提示标准模拟限制");
            Check(opt.IsChecked==false&&!boardEvidence,"棋位图默认关闭");
            var capture=Elements<CheckBox>(dialog).Single(c=>c.Name=="CaptureAfterSupply");
            Check(capture.IsChecked==false&&!captureAfterSupply,"交接采样默认关闭");
            DialogShot(dialog,"joint-evidence");
            opt.IsChecked=capture.IsChecked=true;
            dialog.DialogResult=false;
        }));
        Check(ConfirmJoint(true)==null&&boardEvidence&&!captureAfterSupply,"取消联合预热");
        _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
            var dialog=OwnedWindows.OfType<Window>().Single();
            Elements<CheckBox>(dialog).Single(c=>c.Name=="CaptureAfterSupply").IsChecked=true;
            dialog.DialogResult=true;
        }));
        Check(ConfirmJoint(false)=="xiexu"&&captureAfterSupply&&!boardEvidence,"仅本次允许交接采样");
        AcceptModal();Check(ConfirmJoint(false)=="xiexu"&&!boardEvidence&&!captureAfterSupply,"棋位和采样选择不跨局沿用");
        jointPlan="xiexu";running=true;
        Check(RenderJoint(new(){["state"]="starting"})&&Status.Text=="预热中"&&StartText.Text=="停止等待"
              &&!WaitJoint.IsEnabled&&JointHint.Text.Contains("先不要匹配"),"预热期间不可重复启动");
        Check(RenderJoint(new(){["state"]="running",["waitingBriefing"]=true})&&Status.Text=="可以匹配"
              &&JointHint.Text.Contains("手动匹配标准模拟")&&JointHint.Visibility==Visibility.Visible,"收到预热回执");
        await Shot("joint-ready");
        Check(!RenderJoint(new(){["state"]="running",["modeId"]="mode_multi_funny",["style"]="leithanien",
              ["styleFallbackReason"]="首选流派不可用"})&&Status.Text=="接管中"
              &&StartText.Text=="停止接管"&&Pacts.Text.Contains("莱塔尼亚")&&Pacts.Text.Contains("首选流派不可用")
              &&selection=="xiexu","简报后切换可用流派");
        running=false;jointPlan=null;Reset();
        LoadReplay(0); Reset();Check(selection=="xiexu"&&Launch.IsEnabled&&Observe.IsEnabled,"回放还原流派");
        Check(!UseMaaFolder(""),"MAA 目录校验");
        Go("settings");await Shot("settings");
        if(Saved("court"))await Toggle("court");await Toggle("court");Check(Saved("court"),"写入候选");
        Go("training");await Shot("training");
        var planText=PageText(Other).ToArray();
        Check(planText.Count(t=>t.StartsWith("训练样本 "))==measured.Length&&
              measured.All(m=>planText.Contains(m.Summary)&&planText.Contains(m.Status))&&
              planText.Count(t=>t=="仅供研究")==2&&planText.Any(t=>t.StartsWith(LivePolicy)),"训练计划离线结果");
        if(HasLab&&File.Exists(LabFile("joint-checks"))){
            var button=Elements<Button>(Other).Single(b=>b.Content?.ToString()=="复算多人样本");
            button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent,button));
            var elapsed=Stopwatch.StartNew();
            while(!button.IsEnabled&&elapsed.Elapsed.TotalSeconds<25)await Task.Delay(50);
            Check(button.IsEnabled&&PageText(Other).Any(t=>t.Contains("未接管游戏")&&
                  t.Contains("标准模拟 · 莱塔尼亚精灵")&&t.Contains("险境模拟 · 复奏四合院")),"窗口复算多人样本");
            await Shot("joint-model");
            if(File.Exists(LabFile("guard-checks"))){
                button=Elements<Button>(Other).Single(b=>b.Content?.ToString()=="复核多人保护");
                button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent,button));
                elapsed.Restart();
                while(!button.IsEnabled&&elapsed.Elapsed.TotalSeconds<25)await Task.Delay(50);
                Check(button.IsEnabled&&PageText(Other).Any(t=>t.Contains("进入保护检查")&&
                      t.Contains("拦下")&&t.Contains("估算值")),"窗口复核多人保护");
                await Shot("joint-guard");
            }
            if(File.Exists(LabFile("economy-checks"))){
                button=Elements<Button>(Other).Single(b=>b.Content?.ToString()=="复算限时决策");
                button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent,button));
                elapsed.Restart();
                while(!button.IsEnabled&&elapsed.Elapsed.TotalSeconds<25)await Task.Delay(50);
                Check(button.IsEnabled&&PageText(Other).Any(t=>t.Contains("调参组")&&
                      t.Contains("新开局")&&t.Contains("复测组")&&t.Contains("满手保护")&&t.Contains("未就绪")&&
                      t.Contains("预留不足")&&t.Contains("避开骰子")&&t.Contains("校验组")),"窗口复算限时决策");
                button.BringIntoView();
                await Shot("joint-economy");
            }
        }
        await Toggle("court");Check(!Saved("court"),"移除候选");
        Go("home");Width=MinWidth;Height=MinHeight;await Task.Delay(80);await Shot("small");
        Check(Plans.ActualHeight>=210&&Start.ActualHeight>=42,"最小窗口");
        foreach(var op in new[]{"start","waitJoint","lesson","launcher","probe","image"}){
            try{await Call(op);}catch(Exception){continue;}throw new Exception("验收中不允许调用 "+op);
        }
        var budgetReport=AuditSummary(new(){["rounds"]=new JsonArray(new JsonObject{
            ["round"]=8,["flags"]=new JsonArray("earlyLayout","reserveExhausted","coreProtection")})});
        Check(budgetReport.Contains("提前布阵未核实")&&budgetReport.Contains("就绪预留不足")&&
              budgetReport.Contains("核心保护记录不一致")&&budgetReport.Contains("待核对第 8 回合"),"回合复核原因");
        var intervalReport=AuditSummary(new(){["rounds"]=new JsonArray(
            new JsonObject{["round"]=1,["prepIntervals"]=null},
            new JsonObject{["round"]=2,["prepIntervals"]=new JsonObject{["longestMs"]=5100L}},
            new JsonObject{["round"]=3,["prepIntervals"]=new JsonObject{["longestMs"]=840L}})});
        Check(intervalReport.Contains("第 2 回合整备记录间隔最长 5100 毫秒")&&
              intervalReport.Contains("已测 2/3 回合"),"整备记录间隔");
        foreach(var (device,title) in new[]{("adb","道具补给"),("pc","机密商店"),("","装备选择")}){
            var supplyReport=AuditSummary(new(){["device"]=device,["flags"]=new JsonArray("supplyChain")});
            Check(supplyReport.Contains(title+"的选择、确认或到账记录未通过核验")&&
                  !supplyReport.Contains("已核实入库"),"分端补给复核 "+device);
        }
        var handReport=AuditSummary(new(){["flags"]=new JsonArray("handGuardCount","statusCounts","recoveryBoard")});
        Check(handReport.Contains("满手牌保护未核实")&&handReport.Contains("恢复后棋盘未核实")&&
              handReport.Contains("就绪或重读次数不一致"),"满手牌与恢复复核原因");
        var candidateReport=AuditSummary(new(){["flags"]=new JsonArray("candidateCount","commandDraft")});
        Check(candidateReport.Contains("骰子改选记录不一致")&&candidateReport.Contains("待选指令未确认"),"指令选择复核原因");
        Check(AuditSummary(new(){["settlement"]="defeat",["accepted"]=true}).StartsWith("本局稳定性通过 · 正常败北"),
              "稳定性与胜负分开显示");
        if(Equipped){
            var id="20261223-000000-"+Guid.NewGuid().ToString("N")[..8];
            var folder=Directory.CreateDirectory(Path.Combine(PreviewDir,"runs",id));
            File.WriteAllText(Path.Combine(folder.FullName,"request.json"),
                               JsonSerializer.Serialize(new{session=id,mode="joint",device="adb"}));
            var review=(await Call("audit",new(){["session"]=id}))!.AsObject();
            Check(!Flag(review,"accepted")&&AuditSummary(review).Contains("结算未核实")&&
                  AuditSummary(review).Contains("缺少设备操作记录"),"无操作记录不能通过整局复核");
            var exitConflict=new JsonObject{["flags"]=new JsonArray("workerExit","noDeviceEvidence")};
            Check(AuditSummary(exitConflict).Contains("未能核实控制进程正常退出")&&
                  !AuditSummary(exitConflict).Contains("缺少设备操作记录"),"优先提示实际退出异常");
            bool rejected=false;
            try{await Call("audit",new(){["session"]="../"+id});}catch(InvalidOperationException){rejected=true;}
            Check(rejected,"复核限制在本机记录中");
        }
        int scored=HasLab?(await CheckOfflineModel()).count:0;
        var (jointScored,jointTaken,jointPairs,jointDetail)=HasLab&&File.Exists(LabFile("joint-checks"))?
            await CheckOfflineModel(true):(0,0,0,"");
        if(jointPairs>0)Check(jointDetail.Contains("标准模拟 · 莱塔尼亚精灵")&&
            jointDetail.Contains("险境模拟 · 复奏四合院"),"按模式和流派显示第十批的多人评分");
        var (trialScored,trialTaken,trialPairs,trialDetail)=HasLab&&File.Exists(LabFile("guard-checks"))?
            await CheckOfflineModel(true,true):(0,0,0,"");
        var (timedScored,timedTaken,timedPairs,timedDetail)=HasLab&&File.Exists(LabFile("economy-checks"))?
            await CheckOfflineModel(true,timed:true):(0,0,0,"");
        foreach(var id in AlphaModel.Choices){
            var records=alphaChoices.OfType<JsonObject>().Where(r=>AlphaModel.Matches(r,id)).ToArray();
            Check(records.Count(r=>Val(r,"device")=="adb"&&Val(r,"start")=="jointBriefing")==1,"每个版本验证一次预热");
            if(!Equipped)continue;
            foreach(var device in new[]{"adb","pc"})
                foreach(var mode in new[]{"joint","solo"})
                    Check(records.Count(r=>Val(r,"device")==device&&Val(r,"mode")==mode&&Val(r,"start")=="attach"&&
                        !Flag(r,"squad10"))==1,"两端单人与联合底模请求各一次");
        }
        Check(alphaChoices.Count==(Equipped?15:3)+(control.Squad10Ready?4:0),"单局模型验收请求完整");
        var proc=Process.GetCurrentProcess();
        File.WriteAllText(Path.Combine(PreviewDir,"check.json"),JsonSerializer.Serialize(new {
            passed=true,engine=Equipped,styles=styles.Count,offlineStyles=measured.Length,scored,jointScored,jointTaken,jointPairs,jointDetail,native=true,basePrivate,idleProcessorMs,workingSetMiB=proc.WorkingSet64/1048576,
            trialScored,trialTaken,trialPairs,trialDetail,timedScored,timedTaken,timedPairs,timedDetail,
            alphaDefault=AlphaModel.Default,alphaChoices,
            squad10Ready=control.Squad10Ready,squad10Requests,attachDialogs,allianceReady=control.AllianceReady,allianceRequests,reverseRequests,
            privateMiB=proc.PrivateMemorySize64/1048576,exe=Environment.ProcessPath}));
        Application.Current.Shutdown(0);
    }
}
