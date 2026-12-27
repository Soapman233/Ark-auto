using System.Diagnostics;
using System.Text;
using System.Windows;
using System.Windows.Controls;

namespace ArkAuto;

internal sealed partial class Controller
{
    CancellationTokenSource? sampling;
    internal void StopSampling(){lock(reviewGate)sampling?.Cancel();}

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
                while(await sample.StandardOutput.ReadLineAsync(limit.Token) is string line){
                    if(JsonNode.Parse(line) is not JsonObject data)throw new IOException("无法核对采样进度。");
                    if(data["finished"]?.GetValue<bool>()==true){result=data;break;}
                    progress(data["saved"]!.GetValue<int>(),data["elapsedMs"]!.GetValue<int>());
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
            CoreLine.Text="正在准备只读采样。请优先手动完成本轮操作。";
            var elapsed=Stopwatch.StartNew();
            var first=true;
            var result=await control.SampleSupply((n,ms)=>{
                if(closing||endingSample||n<1)return;
                if(first){
                    first=false;
                    Log($"补给首张已保存，交接后用时 {elapsed.ElapsedMilliseconds} 毫秒。");
                }
                CoreLine.Text=$"只读采样 · 已保存 {n} 张 · 还剩 {Math.Max(0,45-ms/1000)} 秒。请手动选择、确认并查看装备栏。";
            },ticket);
            if(closing)return;
            int saved=result["saved"]?.GetValue<int>()??0;
            CoreLine.Text=Val(result,"message")+(saved>0?$"已保存 {saved} 张，可在「运行记录」复核。":"未保存画面。");
            Log(CoreLine.Text+" 不会自动恢复接管。"+(saved>0?" 采样编号 "+Val(result,"folder"):""));
        }catch(Exception ex){
            if(closing)return;
            CoreLine.Text="交接采样已停止，请继续手动游玩。";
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
                "请在手动游玩的道具补给出现时开始。采样期间由你自己选择、确认并查看装备栏。\n\n"+
                "仅从已连接的 MuMu 0 号机读取官服游戏画面，最多 45 秒、90 帧或 128 MB。完整截图可能包含昵称等信息，保存在本机记录目录的 supply-samples 中，不上传。切出游戏会停止，短暂弹窗仍可能被记录。\n\n"+
                "不会点击、匹配或更改停止标记。现在开始采样？",
                "补给采样",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
            if(busy||running||closing)return;
            active=busy=true;live=null;target="";Buttons();sample.Content="停止采样";
            LampState("准备采样");
            bool savedFrames=false;
            try{
                var result=await control.SampleSupply((n,ms)=>{
                    if(!sample.IsEnabled||closing)return;
                    if(n>0)LampState("只读采样");
                    sample.Content=$"停止采样 · {n} 张 · {Math.Max(0,45-ms/1000)} 秒";
                });
                if(closing)return;
                var saved=result["saved"]?.GetValue<int>()??0;
                savedFrames=saved>0;
                var text=Val(result,"message")+(saved>0?
                    $"\n已保存 {saved} 张。请在「运行记录」点「补给复核」，选择记录后点击「分析」。\n本机目录　supply-samples\\{Val(result,"folder")}":"\n未保存画面。");
                Log(text);
                MessageBox.Show(this,text,"补给采样");
            }catch(Exception ex){if(!closing)Problem(ex);}
            finally{
                active=busy=false;sample.IsEnabled=true;sample.Content="补给采样";
                if(!closing){LampState("待机");Buttons();if(savedFrames)await refreshReview();}
            }
        };
    }
}
