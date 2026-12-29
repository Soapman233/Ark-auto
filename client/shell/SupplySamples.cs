using System.Diagnostics;
using System.Text;
using System.Windows;
using System.Windows.Controls;

namespace ArkAuto;

internal sealed partial class Controller
{
    CancellationTokenSource? sampling;
    internal void StopSampling(){lock(reviewGate)sampling?.Cancel();}

    // Every read that reaches the review timeline has exactly one progress
    // record. A repeated PNG advances the timeline without increasing saved.
    static (int Saved,int Ms) SampleRecord(JsonObject row,int saved,int recorded,int ms,string id)
    {
        int Count(string key)=>row[key] is JsonValue x&&x.TryGetValue<int>(out var n)?n:-1;
        bool Flag(string key,bool value)=>row[key] is JsonValue x&&x.TryGetValue<bool>(out var b)&&b==value;
        int n=Count("saved"),elapsed=Count("elapsedMs"),reads=Count("reads");
        bool done=Flag("finished",true);
        if(done&&n==0&&recorded==0&&!row.ContainsKey("recorded")&&row["message"] is JsonValue error&&
           error.TryGetValue<string>(out var reason)&&!string.IsNullOrWhiteSpace(reason))
            throw new IOException(reason);
        if(!Flag("readOnly",true)||!Flag("verifiedLive",false)||Count("deviceInputs")!=0||
           elapsed<ms||elapsed>60000||reads>90||n>90||
           (done
            ?n!=saved||Count("recorded")!=recorded||reads<recorded||reads>recorded+1||
              row["provenance"] is not JsonObject||row["message"] is not JsonValue message||!message.TryGetValue<string>(out _)
            :!Flag("finished",false)||n<1||n<saved||n>saved+1||reads!=recorded+1||Count("recorded")!=reads))
            throw new IOException($"采样清单与进度不一致，已收到 {saved} 张保存进度。请核对本机目录 supply-samples\\{id}。");
        return (n,elapsed);
    }

    async Task WatchSampleExit()
    {
        // A late exit must also unblock ordinary device checks. No polling or PID lookup.
        Process old;
        lock(reviewGate){
            if(!unconfirmedSample||unconfirmedSupply==null)return;
            old=unconfirmedSupply;
        }
        try{
            await old.WaitForExitAsync();
            lock(reviewGate){
                if(ReferenceEquals(old,unconfirmedSupply))SupplyExitedLocked();
            }
        }catch(Exception ex) when(ex is IOException or InvalidOperationException or System.ComponentModel.Win32Exception){
            // Leave the original handle for the next explicit start or close to check.
        }
    }

    internal async Task<JsonObject> SampleSupply(Action<int,int> progress,SupplyHandoff? ticket=null)
    {
        var id=Guid.NewGuid().ToString("N");
        var info=new ProcessStartInfo(python){
            WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,
            RedirectStandardInput=true,RedirectStandardOutput=true,StandardOutputEncoding=Encoding.UTF8
        };
        foreach(var arg in new[]{"-B","-X","utf8","tools/desktop_supply_capture.py",id})info.ArgumentList.Add(arg);
        if(ticket!=null){
            ticket.Verify(root);
            info.ArgumentList.Add("--handoff");
            info.ArgumentList.Add(ticket.Session);
        }
        // A late user stop must not extend the original hard deadline.
        using var total=new CancellationTokenSource(TimeSpan.FromSeconds(55));
        using var limit=CancellationTokenSource.CreateLinkedTokenSource(total.Token);
        using var cancel=new CancellationTokenSource();
        BeginSupply(cancel,true);
        try{
            var sample=new Process{StartInfo=info};
            try{if(!sample.Start())throw new IOException("未能启动只读采样。");}
            catch{sample.Dispose();throw;}
            try{
                using var signal=cancel.Token.Register(()=>{
                    limit.CancelAfter(TimeSpan.FromSeconds(5));
                    try {sample.StandardInput.Close();}
                    catch(Exception ex) when(ex is IOException or InvalidOperationException){}
                });
                if(ticket!=null){
                    // The child holds the shared lock and its marker snapshot before
                    // the parent checks the exact identity from the launch dialog.
                    using var handshake=CancellationTokenSource.CreateLinkedTokenSource(cancel.Token,limit.Token);
                    handshake.CancelAfter(TimeSpan.FromSeconds(5));
                    var line=await sample.StandardOutput.ReadLineAsync(handshake.Token);
                    if(line==null||JsonNode.Parse(line) is not JsonObject accepted||
                       accepted["awaitingPermit"]?.GetValue<bool>()!=true||accepted["session"]?.ToString()!=ticket.Session||
                       accepted["sample"]?.ToString()!=id||accepted.Count!=3)
                        throw new IOException("无法核实本局采样许可，未开始采样。");
                    ticket.Verify(root);
                    handshake.Token.ThrowIfCancellationRequested();
                }
                // The pipe remains open until stop, exit or parent shutdown.
                cancel.Token.ThrowIfCancellationRequested();
                sample.StandardInput.BaseStream.WriteByte((byte)'1');
                sample.StandardInput.BaseStream.Flush();
                JsonObject? result=null;
                int saved=0,recorded=0,elapsed=0;
                while(await sample.StandardOutput.ReadLineAsync(limit.Token) is string line){
                    if(JsonNode.Parse(line) is not JsonObject data)throw new IOException("无法核对采样进度。");
                    (saved,elapsed)=SampleRecord(data,saved,recorded,elapsed,id);
                    if(data["finished"]?.GetValue<bool>()==true){result=data;break;}
                    recorded++;
                    progress(saved,elapsed);
                }
                await sample.WaitForExitAsync(limit.Token);
                if(sample.ExitCode!=0||result==null)throw new IOException("采样中断，请在记录目录核对已保存的图片。");
                result["folder"]=id;
                return result;
            }finally{
                await FinishSupplyProcess(sample,true);
            }
        }catch(OperationCanceledException){
            if(cancel.IsCancellationRequested)throw new IOException("采样已中断，请在记录目录核对已保存的图片。");
            throw new IOException("只读采样超时，已请求停止。");
        }finally{
            EndSupply();
            _=WatchSampleExit();
        }
    }
}

public partial class Shell
{
    bool handoffSampling,endingSample;

    void StopHandoffSample()
    {
        if(endingSample||closing)return;
        endingSample=true;Buttons();
        control.StopSampling();
    }

    // Called only on the current run's verified exit, while the UI is busy.
    // Do not open a modal or take focus away from the player's countdown.
    async Task TryHandoffSample(JsonObject status)
    {
        var ticket=control.TakeCapture(status);
        if(closing)return;
        if(ticket==null){
            CoreLine.Text="未核实本局补给交接回执，未启动采样。请优先完成游戏操作。";
            Log(CoreLine.Text,"warn");
            return;
        }
        handoffSampling=true;endingSample=false;
        try {
            Buttons();
            CoreLine.Text="正在准备只读采样。请以游戏画面为准，无需等待采样。";
            var elapsed=Stopwatch.StartNew();
            var first=true;
            var result=await control.SampleSupply((n,ms)=>{
                if(closing||endingSample||n<1)return;
                if(first){
                    first=false;
                    Log($"补给首张已保存，交接后用时 {elapsed.ElapsedMilliseconds} 毫秒。");
                }
                CoreLine.Text=$"只读采样 · 已保存 {n} 张 · 采样最多还剩 {Math.Max(0,45-ms/1000)} 秒。回整备后请展开装备栏。回合或提交结果不明时请勿补点。";
            },ticket);
            if(closing)return;
            int saved=result["saved"]?.GetValue<int>()??0;
            bool partial=Val(result,"reads")!=Val(result,"recorded");
            CoreLine.Text=Val(result,"message")+(saved>0?$"已保存 {saved} 张，"+(partial?"末次读取未收录。":"")+"请在「运行记录」按日志编号复核本人回合、选中格、确认和装备栏变化。":"未保存画面。");
            Log(CoreLine.Text+" 不会自动恢复接管。"+(saved>0?" 采样编号 "+Val(result,"folder"):""),partial||saved==0?"warn":"");
        }catch(Exception ex){
            if(closing)return;
            CoreLine.Text=ex.Message=="未能确认采样程序已退出。"
                ?"采样程序退出待核对，请勿重复启动。":"交接采样未正常完成，请查看日志。";
            Log(CoreLine.Text+" "+ex.Message,"warn");
        }finally{
            handoffSampling=endingSample=false;
            if(!closing)Buttons();
        }
    }

    string? ChooseSupplyImport()
    {
        var dialog=new Microsoft.Win32.OpenFileDialog{
            Title="从本机旧版 supply-samples 目录选择采样清单",
            Filter="补给采样清单 (sample.json)|sample.json",
            CheckFileExists=true,CheckPathExists=true,Multiselect=false,
            DereferenceLinks=false,RestoreDirectory=true,AddToRecent=false
        };
        if(dialog.ShowDialog(this)!=true)return null;
        var path=dialog.FileName;
        var id=SupplyReviewData.ImportId(path);
        var answer=MessageBox.Show(this,
            $"将编号 {id[..8]} 的采样清单、帧记录和截图复制到本机运行记录。截图可能包含昵称等个人信息。\n\n"+
            "只导入这份离线采样，不连接或接管设备，不上传，也不会自动分析或展示截图。已有记录不会被覆盖。\n\n确认导入？",
            "导入采样",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No);
        return answer==MessageBoxResult.Yes?path:null;
    }

    void AddSampleButton(WrapPanel row)
    {
        // Wrap the related actions together on narrow history pages.
        var actions=new WrapPanel{Margin=new Thickness(0,4,0,0)};
        row.Children.Add(actions);
        var sample=new Button{Content="补给采样",Margin=new Thickness(10,0,0,0),
            ToolTip="手动游玩时，短时只读记录 MuMu 0 号机的补给画面。需另行确认。"};
        actions.Children.Add(sample);
        var refreshReview=AddSupplyReview(actions,sample);
        var active=false;
        sample.Click+=async (_,_)=>{
            if(active){
                sample.Content="正在停止";sample.IsEnabled=false;
                control.StopSampling();
                return;
            }
            if(preview||busy||running||closing||Replay||!Equipped)return;
            if(Device!="adb"||port!="16384"){
                MessageBox.Show(this,"请先选择 MuMu 0 号机，端口 16384。","补给采样");
                return;
            }
            if(MessageBox.Show(this,
                "请在道具补给即将出现时开始。按游戏倒计时手动操作，记录本人回合、选中格号和名称、确认前后的画面。回到整备后展开装备栏核对新增道具。结果不明时勿补点。\n\n"+
                "仅从已连接的 MuMu 0 号机读取官服游戏画面，最多 45 秒、90 次读取或 128 MB。完整截图可能包含昵称等信息，保存在本机记录目录的 supply-samples 中，不上传。切出游戏会停止，短暂弹窗仍可能被记录。\n\n"+
                "不会点击、匹配或更改停止标记。现在开始采样？",
                "补给采样",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
            if(busy||running||closing)return;
            active=busy=true;live=null;target="";Buttons();sample.Content="停止采样";
            LampState("准备采样");
            JsonObject? captured=null;
            try{
                var result=await control.SampleSupply((n,ms)=>{
                    if(!sample.IsEnabled||closing)return;
                    if(n>0)LampState("只读采样");
                    sample.Content=$"停止采样 · {n} 张 · 最多还剩 {Math.Max(0,45-ms/1000)} 秒";
                });
                if(closing)return;
                var saved=result["saved"]?.GetValue<int>()??0;
                if(saved>0)captured=result;
                var text=Val(result,"message")+(Val(result,"reads")!=Val(result,"recorded")?"末次读取未收录。":"")+(saved>0?
                    $"\n已保存 {saved} 张。列表刷新后点「补给复核」，核对完整编号后选择本次记录。短暂画面可用「逐帧分析」。\n本机目录　supply-samples\\{Val(result,"folder")}":"\n未保存画面。");
                Log(text);
                MessageBox.Show(this,text,"补给采样");
            }catch(Exception ex){if(!closing)Problem(ex);}
            finally{
                active=busy=false;sample.IsEnabled=true;sample.Content="补给采样";
                if(!closing){LampState("待机");Buttons();await refreshReview(captured);}
            }
        };
    }
}
