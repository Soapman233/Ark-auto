using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;

using System.Windows;
using System.Windows.Controls;

namespace ArkAuto;

internal sealed partial class Controller
{
    readonly object reviewGate=new();
    CancellationTokenSource? reviewing;
    TaskCompletionSource<bool>? supplyDone;
    Process? unconfirmedSupply;
    bool unconfirmedSample;

    // Only the original Process owns the handle. Never infer exit from a PID or pipe EOF.
    bool SupplyExitedLocked()
    {
        if(unconfirmedSupply==null)return true;
        try{
            if(!unconfirmedSupply.HasExited)return false;
        }catch(Exception ex) when(ex is InvalidOperationException or System.ComponentModel.Win32Exception){
            return false;
        }
        unconfirmedSupply.Dispose();
        unconfirmedSupply=null;
        if(unconfirmedSample)probing=false;
        unconfirmedSample=false;
        return true;
    }

    void BeginSupply(CancellationTokenSource cancel,bool sample)
    {
        lock(reviewGate){
            if(supplyDone!=null)throw new InvalidOperationException("已有补给采样或复核正在进行。");
            if(!SupplyExitedLocked())throw new IOException("尚未确认上次补给程序已退出，请稍后重试。");
            if(sample){
                if(smoke||!Equipped||CatalogOnly||worker!=null||probing||launching)
                    throw new InvalidOperationException("请先结束当前任务。");
                probing=true;verified=null;sampling=cancel;
            }else reviewing=cancel;
            supplyDone=new(TaskCreationOptions.RunContinuationsAsynchronously);
        }
    }

    void EndSupply()
    {
        lock(reviewGate){
            if(sampling!=null&&unconfirmedSupply==null)probing=false;
            sampling=reviewing=null;
            supplyDone!.TrySetResult(unconfirmedSupply==null);
            supplyDone=null;
        }
    }

    internal Task<bool>? StopSupplyForClose()
    {
        lock(reviewGate){
            if(supplyDone==null)return SupplyExitedLocked()?null:Task.FromResult(false);
            var completion=supplyDone.Task;
            sampling?.Cancel();
            reviewing?.Cancel();
            return completion;
        }
    }

    async Task FinishSupplyProcess(Process process,bool sample)
    {
        try{
            if(!process.HasExited){
                try{process.Kill(entireProcessTree:true);}
                catch(InvalidOperationException) when(process.HasExited){}
                using var cleanup=new CancellationTokenSource(TimeSpan.FromSeconds(3));
                await process.WaitForExitAsync(cleanup.Token).ConfigureAwait(false);
            }
        }catch(Exception ex){
            lock(reviewGate){
                unconfirmedSupply=process;
                unconfirmedSample=sample;
            }
            throw new IOException(sample?"未能确认采样程序已退出。":"未能确认复核程序已退出。",ex);
        }
        process.Dispose();
    }

    internal void StopReview()
    {
        lock(reviewGate) reviewing?.Cancel();
    }

    internal static ProcessStartInfo SupplyReviewStart(string root,string python,string? id,string? file,string? sha,
                                                       string? importPath=null,string? allFramesManifest=null)
    {
        if(allFramesManifest!=null&&(id==null||file!=null||sha!=null||importPath!=null||
            !Regex.IsMatch(allFramesManifest,@"\A[0-9a-f]{64}\z")))
            throw new ArgumentException("逐帧分析需要选定会话及有效的采样清单校验值。");
        if(id!=null&&!Regex.IsMatch(id,@"\A[0-9a-f]{32}\z")||
           (file==null)!=(sha==null)||
           file!=null&&(id==null||!Regex.IsMatch(file,@"\Aframe-0[0-8][0-9]\.png\z")||
                        !Regex.IsMatch(sha!,@"\A[0-9a-f]{64}\z")))
            throw new ArgumentException("采样编号、文件名或校验值无效。");
        var info=new ProcessStartInfo(python){
            WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,
            RedirectStandardOutput=true,RedirectStandardError=true,
            StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8
        };
        foreach(var a in new[]{"-B","-X","utf8","tools/desktop_supply_review.py"})info.ArgumentList.Add(a);
        if(importPath!=null){
            if(id!=null)throw new ArgumentException("导入采样时不能同时打开记录。");
            SupplyReviewData.ImportId(importPath);
            SupplyReviewData.RequireLocalDrive(new DriveInfo(importPath[..3]).DriveType);
            info.ArgumentList.Add("--import-session");info.ArgumentList.Add(importPath);
        }else if(id==null)info.ArgumentList.Add("--list");
        else {
            info.ArgumentList.Add("--session");info.ArgumentList.Add(id);
            if(allFramesManifest!=null)
                foreach(var a in new[]{"--all-frames","--manifest-sha",allFramesManifest})info.ArgumentList.Add(a);
            else if(file!=null)
                foreach(var a in new[]{"--image",file,"--sha",sha!})info.ArgumentList.Add(a);
        }
        return info;
    }

    static async Task<string> ReviewOutput(Stream stream,int limit,bool capture,CancellationToken token)
    {
        var buffer=new byte[16384];
        using var bytes=new MemoryStream();
        for(;;){
            int n=await stream.ReadAsync(buffer.AsMemory(),token).ConfigureAwait(false);
            if(n==0)break;
            if((limit-=n)<0)throw new InvalidDataException("复核输出超出长度限制。");
            if(capture)bytes.Write(buffer,0,n);
        }
        if(!capture)return "";
        try{return new UTF8Encoding(false,true).GetString(bytes.GetBuffer(),0,(int)bytes.Length);}
        catch(DecoderFallbackException ex){throw new InvalidDataException("复核输出编码无效。",ex);}
    }

    internal static JsonObject ParseSupplyReview(string output)
    {
        static void Validate(JsonElement item,bool escaped){
            if(item.ValueKind==JsonValueKind.Object){
                var names=new HashSet<string>(StringComparer.Ordinal);
                foreach(var field in item.EnumerateObject()){
                    if(!names.Add(field.Name))throw new InvalidDataException("复核结果字段重复。");
                    Validate(field.Value,escaped);
                }
            }else if(item.ValueKind==JsonValueKind.Array){
                foreach(var child in item.EnumerateArray())Validate(child,escaped);
            }else if(escaped&&item.ValueKind==JsonValueKind.String){
                // Reject unpaired JSON surrogate escapes before returning a lazy JsonObject.
                _=item.GetString();
            }
        }
        int end=output.Length;
        while(end>0&&output[end-1] is '\r' or '\n')end--;
        int start=end==0?0:output.LastIndexOf('\n',end-1)+1;
        try {
            using var doc=JsonDocument.Parse(output.AsMemory(start,end-start),new JsonDocumentOptions{MaxDepth=12});
            var row=doc.RootElement;
            Validate(row,output.IndexOf("\\u",start,end-start,StringComparison.Ordinal)>=0);
            if(row.ValueKind!=JsonValueKind.Object||!row.TryGetProperty("ok",out var ok)||
               ok.ValueKind is not (JsonValueKind.True or JsonValueKind.False))
                throw new InvalidDataException("未收到有效的复核结果。");
            if(!ok.GetBoolean()){
                if(row.TryGetProperty("message",out var reason)&&reason.ValueKind==JsonValueKind.String&&
                   reason.GetString() is {Length:>0 and <=256} message&&!Regex.IsMatch(message,@"[\x00-\x1f\x7f]"))
                    throw new InvalidDataException(message);
                throw new InvalidDataException("复核失败，请检查采样文件。");
            }
            return JsonObject.Create(row.Clone())!;
        }catch(Exception ex) when(ex is JsonException or InvalidOperationException){
            throw new InvalidDataException("无法解析复核结果。",ex);
        }
    }

    async Task<JsonObject> RunSupplyReview(ProcessStartInfo info,bool image,CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        var process=new Process{StartInfo=info};
        try{if(!process.Start())throw new IOException("无法启动本地复核。");}
        catch{process.Dispose();throw;}
        try {
            var output=ReviewOutput(process.StandardOutput.BaseStream,image?16*1024*1024+65536:1024*1024,true,token);
            var errors=ReviewOutput(process.StandardError.BaseStream,256*1024,false,token);
            // Fail on either full pipe without waiting for the other pipe to close.
            var first=await Task.WhenAny(output,errors).WaitAsync(token).ConfigureAwait(false);
            await first.ConfigureAwait(false);
            string text=await output.WaitAsync(token).ConfigureAwait(false);
            await errors.WaitAsync(token).ConfigureAwait(false);
            await process.WaitForExitAsync(token).ConfigureAwait(false);
            if(process.ExitCode!=0)throw new InvalidDataException("复核程序异常退出。");
            return ParseSupplyReview(text);
        }finally{
            await FinishSupplyProcess(process,false).ConfigureAwait(false);
        }
    }

    internal async Task<JsonObject> ReviewSupply(string? id=null,string? file=null,string? sha=null,
                                                 string? importPath=null,string? allFramesManifest=null)
    {
        using var cancel=new CancellationTokenSource();
        using var limit=CancellationTokenSource.CreateLinkedTokenSource(cancel.Token);
        BeginSupply(cancel,false);
        try {
            limit.CancelAfter(TimeSpan.FromSeconds(allFramesManifest==null?75:1830));
            var response=await Task.Run(()=>{
                var info=SupplyReviewStart(root,python,id,file,sha,importPath,allFramesManifest);
                return RunSupplyReview(info,file!=null,limit.Token);
            },limit.Token).ConfigureAwait(false);
            limit.Token.ThrowIfCancellationRequested();
            return response;
        }catch(OperationCanceledException) when(!cancel.IsCancellationRequested){
            throw new IOException(allFramesManifest==null?"采样复核超时，请稍后重试。":"逐帧分析超时，请重试或使用「分析」抽检。");
        }catch(System.ComponentModel.Win32Exception ex){
            throw new IOException("无法启动或停止本地复核，请检查引擎。",ex);
        }finally{
            EndSupply();
        }
    }
}

internal static class SupplyReviewData
{
    internal sealed record Session(string Id,string Title,bool Valid,string Manifest,
                                   int Reads,int Saved,int ElapsedMs,bool Partial);
    internal sealed record Frame(string File,string Sha,string Line,string Slots,int Ms,bool Bound,
                                 string Focus="",string BreakBefore="");
    internal sealed record Result(Session Owner,string Summary,Frame[] Frames)
    {
        // Each analysis owns a fresh set of frames. Value-equal frames from a
        // previous analysis are not valid handles for this one.
        internal bool Matches(Session? session,int index,Frame? frame)=>
            ReferenceEquals(session,Owner)&&index>=0&&index<Frames.Length&&frame?.Bound==true&&
            ReferenceEquals(Frames[index],frame);

        internal int Adjacent(int current,int step)
        {
            if(current<0||current>=Frames.Length||step is not (-1 or 1)||!Frames[current].Bound)return -1;
            int target=current+step;
            return target>=0&&target<Frames.Length&&Frames[target].Bound?target:-1;
        }

        internal string Timing(int current)
        {
            if(current<0||current>=Frames.Length)return "";
            if(!Frames[current].Bound)return "会话编号不符，已隔离。";
            string Interval(int right){
                var left=Frames[right-1];var frame=Frames[right];
                if(!left.Bound||!frame.Bound)return "会话不符";
                var note=frame.BreakBefore.Length>0?"（"+frame.BreakBefore+"）":"";
                return $"{frame.Ms-left.Ms} ms{note}";
            }
            var before=current==0?"首张":"距前张 "+Interval(current);
            var after=current+1==Frames.Length?"末张":"距后张 "+Interval(current+1);
            return $"+{Frames[current].Ms/1000.0:0.000} 秒　{before}　{after}";
        }

        // Positions refer to the original chronological list, including unscanned images.
        internal int NextFocus(int current)
        {
            if(current < -1||current>=Frames.Length)return -1;
            for(int n=1;n<=Frames.Length;n++){
                int i=(current+n)%Frames.Length;
                if(Frames[i].Focus.Length>0)return i;
            }
            return -1;
        }
    }

    sealed record Signal(int Index,int Ms,string Phase,int Taken,int? Expires,string? Context);

    // Some exports have additional scope markers. Never pair a missing,
    // malformed or different scope with an otherwise plausible neighbour.
    static string? Context(JsonObject row,string session)
    {
        string key="";
        foreach(string name in new[]{"session","game","round"}){
            if(!row.ContainsKey(name))continue;
            if(row[name] is not JsonValue value)return null;
            if(name!="round"&&value.TryGetValue<string>(out var text)){
                if(string.IsNullOrWhiteSpace(text)||text.Length>96||text.Any(char.IsControl)||
                   text.Trim().Equals("unknown",StringComparison.OrdinalIgnoreCase)||
                   name=="session"&&text!=session)return null;
                key+=$"{name}:{text.Length}:{text}";
            }else if(name!="session"&&value.TryGetValue<int>(out int n)&&n>=0&&
                     (name!="round"||n is >=1 and <=14))key+=$"{name}={n}";
            else return null;
        }
        return key;
    }

    // These are locations to inspect, never evidence of a local turn or a receipt.
    // A pair must be adjacent in both the saved list and the original read stream.
    static Frame[] MarkFocus(List<Frame> frames,List<Signal> signals)
    {
        var seen=new HashSet<string>(StringComparer.Ordinal);
        Signal? prior=null;
        int? lastTaken=null;
        int low=int.MaxValue,high=int.MinValue;
        void Mark(int i,string reason){
            if(frames[i].Focus.Length==0)frames[i]=frames[i] with {Focus=reason};
        }
        void Divide(int i,string reason,bool priority=false){
            if(i>0&&i<frames.Count&&(priority||frames[i].BreakBefore.Length==0))
                frames[i]=frames[i] with {BreakBefore=reason};
        }
        void Reset(){
            prior=null;lastTaken=null;low=int.MaxValue;high=int.MinValue;
        }
        for(int i=0;i<signals.Count;i++){
            var s=signals[i];
            if(!frames[i].Bound){
                Divide(i,"会话不符",true);Divide(i+1,"会话不符");
                Reset();continue;
            }
            if(s.Phase=="supply_unknown")Mark(i,"补给轮次待核对");
            if(s.Phase=="return_to_decision")Mark(i,"回到决策提示");
            if(i>0){
                var previous=signals[i-1];
                if(!frames[i-1].Bound)Divide(i,"会话不符",true);
                else if(s.Context!=previous.Context)Divide(i,"范围变化",true);
                else if(s.Index!=previous.Index+1)Divide(i,"读取不连续",true);
                else if(s.Ms==previous.Ms)Divide(i,"同一时刻",true);
                else if(s.Ms-previous.Ms>=2000)Divide(i,"长间隔",true);
                if(frames[i].BreakBefore.Length!=0)Reset();
            }
            string gap=!seen.Add(frames[i].Sha)?"重复画面":s.Context==null?"范围不明":s.Phase switch {
                "unknown"=>"画面待查","unscanned"=>"未抽检","conflict"=>"页面冲突",_=>""
            };
            if(gap.Length>0){
                Divide(i,gap);Divide(i+1,gap);
                Reset();continue;
            }
            if(s.Phase=="peer"&&s.Expires is int expiry){
                // Every clock in a group must admit a common expiry, not just
                // each adjacent pair. Missing readings cannot reset occupancy.
                if(lastTaken is int before&&((before&s.Taken)!=before||
                   Math.Max(high,expiry)-Math.Min(low,expiry)>=1000)){
                    Divide(i,(before&s.Taken)!=before?"占格冲突":"读秒冲突");
                    Reset();
                }
                low=Math.Min(low,expiry);high=Math.Max(high,expiry);
                lastTaken=s.Taken;
            }
            if(prior!=null){
                if(prior.Phase=="peer"&&s.Phase=="peer"&&prior.Taken!=s.Taken){
                    Mark(i-1,"占格变化前");Mark(i,"占格变化后");
                }else if((prior.Phase is "peer" or "supply_unknown")&&s.Phase=="preparation"){
                    Mark(i-1,"整备前的补给画面");Mark(i,"补给后见整备");
                }else if(prior.Phase=="peer"&&s.Phase=="supply_unknown"){
                    Mark(i-1,"轮次待核对前一帧");
                }else if(prior.Phase=="supply_unknown"&&s.Phase=="peer"){
                    Mark(i,"轮次待核对后一帧");
                }else if(s.Phase=="return_to_decision"&&(prior.Phase is "peer" or "supply_unknown")){
                    Mark(i-1,"回到决策提示前");
                }
            }
            if(s.Phase is "preparation" or "return_to_decision"){
                Divide(i+1,"页面分隔");Reset();
            }
            else prior=s;
        }
        return frames.ToArray();
    }

    static InvalidDataException Invalid()=>new("采样记录不完整或已变化，请返回运行记录重新选择。");
    static int Count(JsonObject row,string key,int max=90)=>
        row[key] is JsonValue v&&v.TryGetValue<int>(out var n)&&n>=0&&n<=max?n:throw Invalid();
    static string Text(JsonObject row,string key,int max=96)=>
        row[key] is JsonValue v&&v.TryGetValue<string>(out var s)&&s.Length<=max&&!s.Any(char.IsControl)?s:throw Invalid();
    static bool Flag(JsonObject row,string key,bool value)=>
        row[key] is JsonValue v&&v.TryGetValue<bool>(out var b)&&b==value;
    static bool Hex(string s,int length)=>s.Length==length&&s.All(c=>c is >= '0' and <= '9' or >= 'a' and <= 'f');

    static void RequireOffline(JsonObject data)
    {
        if(!Flag(data,"ok",true)||!Flag(data,"ready",false)||!Flag(data,"verifiedLive",false)||
           Count(data,"deviceInputs")!=0)throw Invalid();
    }

    static void RequireSession(JsonObject data,Session session)
    {
        RequireOffline(data);
        if(!session.Valid||!Hex(session.Id,32)||!Hex(session.Manifest,64)||
           Text(data,"manifestSha")!=session.Manifest)throw Invalid();
    }

    // Pure syntax check before querying a drive. The importer also checks the
    // drive and rejects reparse points along the entire source path.
    internal static string ImportId(string path)
    {
        var parts=path.Split('\\','/');
        if(parts.Length<4||parts[0].Length!=2||!char.IsAsciiLetter(parts[0][0])||parts[0][1]!=':'||
           parts[^3]!="supply-samples"||!Hex(parts[^2],32)||parts[^1]!="sample.json"||
           parts.Skip(1).Any(p=>p.Length==0||p.EndsWith('.')||p.EndsWith(' ')||
               p.Any(c=>char.IsControl(c)||"<>:\"|?*".Contains(c))))
            throw new InvalidDataException(@"请选择本机 supply-samples\会话编号\sample.json，保留原始目录结构。");
        return parts[^2];
    }

    internal static void RequireLocalDrive(DriveType type)
    {
        if(type is not (DriveType.Fixed or DriveType.Removable or DriveType.Ram))
            throw new InvalidDataException("请先将完整的采样目录复制到本机磁盘。");
    }

    static Session ReadSession(JsonObject row,string id,string date)
    {
        var manifest=Text(row,"manifestSha");
        int reads=Count(row,"reads"),saved=Count(row,"saved",reads),elapsed=Count(row,"elapsedMs",60000);
        var partial=Flag(row,"partial",true);
        if(!Hex(manifest,64)||saved==0||!Flag(row,"partial",partial)||partial&&saved==reads)throw Invalid();
        return new(id,$"{date}　{saved} 张 / {reads} 次读取　{id[..8]}",true,
                   manifest,reads,saved,elapsed,partial);
    }

    internal static (Session Item,bool Imported) ImportResult(JsonObject data,string expectedId)
    {
        RequireOffline(data);
        bool imported=Flag(data,"imported",true);
        if(!Hex(expectedId,32)||Text(data,"id")!=expectedId||!Flag(data,"imported",imported))throw Invalid();
        return (ReadSession(data,expectedId,"本次导入"),imported);
    }

    internal static Session[] Sessions(JsonObject data)
    {
        RequireOffline(data);
        if(data["samples"] is not JsonArray {Count: <=50} rows)throw Invalid();
        var sessions=new List<Session>();
        var seen=new HashSet<string>();
        foreach(var row in rows.OfType<JsonObject>()){
            try{
                var id=Text(row,"id");
                if(!Hex(id,32)||!seen.Add(id))continue;
                var date=Text(row,"created");
                if(DateTimeOffset.TryParse(date,out var when))date=when.ToString("yyyy-MM-dd HH:mm:ss");
                if(!Flag(row,"valid",true)){
                    sessions.Add(new(id,$"{date}　记录不完整　{id[..8]}",false,"",0,0,0,false));
                    continue;
                }
                sessions.Add(ReadSession(row,id,date));
            }catch(InvalidDataException){ /* Keep unrelated sessions available. */ }
        }
        return sessions.ToArray();
    }

    internal static bool PendingImports(JsonObject data)=>
        data["pendingImports"] is JsonValue flag&&flag.TryGetValue<bool>(out var pending)&&pending;

    internal static Session[] AfterImport(Session[] listed,Session item,bool imported)
    {
        // The backend lists only the newest 50 folders. A verified duplicate
        // can be older. Keep it selectable on this page without opening it.
        var match=listed.FirstOrDefault(s=>s.Id==item.Id);
        if(!imported&&match==null&&listed.Length==50)return [item,..listed];
        if(match==null||match!=(item with {Title=match.Title}))throw Invalid();
        return listed;
    }

    internal static Result Parse(JsonObject data,Session session,bool allFrames=false)
    {
        RequireSession(data,session);
        if(allFrames?Text(data,"scanMode")!="all":data.ContainsKey("scanMode"))throw Invalid();
        if(Text(data,"id")!=session.Id||data["frames"] is not JsonArray {Count: <=90} rows)throw Invalid();
        var reads=Count(data,"reads");
        var saved=Count(data,"saved",reads);
        var elapsed=Count(data,"elapsedMs",60000);
        var reviewed=Count(data,"reviewed",allFrames?saved:Math.Min(saved,14));
        if(saved==0||allFrames&&reviewed!=saved||rows.Count!=saved||reads!=session.Reads||saved!=session.Saved||
           elapsed!=session.ElapsedMs||!Flag(data,"partial",session.Partial))throw Invalid();
        var frames=new List<Frame>();
        var signals=new List<Signal>();
        int previous=0,time=0,scanned=0,prompts=0,preps=0,lastPrompt=-1;
        foreach(var node in rows){
            if(node is not JsonObject row||row["taken"] is not JsonArray {Count: <=3} taken)throw Invalid();
            int index=Count(row,"index",reads-(session.Partial?1:0)),ms=Count(row,"readMs",Math.Min(elapsed,44999));
            var file=Text(row,"file");
            var sha=Text(row,"sha256");
            if(index<=previous||previous==0&&index!=1||ms<time||!Hex(sha,64)||file!=$"frame-{frames.Count:000}.png")throw Invalid();
            var phase=Text(row,"phase");
            bool prompt=false;
            if(allFrames||row.ContainsKey("promptHint")){
                if(phase=="unscanned"||row["promptHint"] is not JsonValue valueHint||
                   !valueHint.TryGetValue<bool>(out prompt)||prompt&&phase!="conflict"||
                   !allFrames&&!prompt)throw Invalid();
            }
            var label=phase switch {
                "peer"=>"队友决策中","supply_unknown"=>"补给轮次待核对","unknown"=>"画面待核对",
                "return_to_decision"=>"回到决策提示","conflict"=>"其他页面或提示冲突",
                "preparation"=>"整备画面","unscanned"=>"可查看原图",_=>throw Invalid()
            };
            if(Text(row,"label")!=label||phase!="peer"&&taken.Count!=0||!row.ContainsKey("seconds"))throw Invalid();
            if(phase!="unscanned")scanned++;
            var slots=new SortedSet<int>();
            foreach(var value in taken)
                if(value is not JsonValue slot||!slot.TryGetValue<int>(out var n)||n is <1 or >6||!slots.Add(n))throw Invalid();
            var seconds="";
            int? expires=null;
            if(row["seconds"]!=null){
                var max=phase switch {"peer"=>30,"preparation"=>215,_=>throw Invalid()};
                var n=Count(row,"seconds",max);
                if(n==0)throw Invalid();
                expires=ms+1000*n;
                seconds=$"　余 {n} 秒";
            }else if(phase=="peer")throw Invalid();
            if(phase=="unscanned")label="未抽检，可查看原图";
            bool bound=!row.ContainsKey("session")||row["session"] is JsonValue sid&&
                       sid.TryGetValue<string>(out var source)&&source==session.Id;
            if((allFrames||prompt)&&!bound)throw Invalid();
            if(bound&&prompt){prompts++;lastPrompt=frames.Count;}
            if(bound&&phase=="preparation")preps++;
            var detail=prompt?"仅识别到文字，无法确认道具到账":!bound?"会话编号不符":phase=="unscanned"?"未抽检，需核对原图":
                       slots.Count==0?"暂无已核实占位":"已核实占用第 "+string.Join("、",slots)+" 格";
            var line=bound?$"第 {index} 帧　+{ms/1000.0:0.000} 秒{seconds}\n{label}":$"第 {index} 帧　已隔离";
            frames.Add(new(file,sha,line,detail,ms,bound,prompt?"确认提示文字":""));
            signals.Add(new(index,ms,phase,slots.Sum(n=>1<<n),expires,Context(row,session.Id)));
            previous=index;time=ms;
        }
        if(scanned!=reviewed)throw Invalid();
        var partial=session.Partial?"　末次读取未保存。":"";
        var mode=allFrames?"已逐帧分析":"已抽检";
        // The timeline can locate a later picture, never confirm ownership
        // or delivery. Don't join separate reads across scope or clock gaps.
        string locate="未定位确认文字，请查看原图。";
        if(lastPrompt>=0){
            var first=signals[lastPrompt];
            string at=$"末次提示 +{first.Ms/1000.0:0.000} 秒";
            locate=at+"，之后未定位整备。";
            var seen=new HashSet<string>(frames.Take(lastPrompt+1).Select(f=>f.Sha));
            for(int i=lastPrompt+1;i<signals.Count;i++){
                var s=signals[i];
                var prior=signals[i-1];
                if(!frames[i].Bound||first.Context==null||s.Context!=first.Context||
                   s.Index!=prior.Index+1||s.Ms<=prior.Ms||s.Ms-prior.Ms>=2000||
                   !seen.Add(frames[i].Sha)||s.Phase is "unscanned" or "unknown" or "conflict"){
                    locate=at+"，之后有记录间隔或未核对画面。";
                    break;
                }
                if(s.Phase=="preparation"){
                    locate=at+$"，后续整备 +{s.Ms/1000.0:0.000} 秒。";
                    break;
                }
            }
        }
        return new(session,$"{mode} {reviewed} 张　可查 {frames.Count(f=>f.Bound)} 张　采样 {elapsed/1000.0:0.0} 秒"+partial+
                   $"\n确认文字 {prompts} 张 · 整备 {preps} 张。{locate}\n请核对本人回合、选中格、确认和装备栏变化。提示文字不能证明入库。",
                   MarkFocus(frames,signals));
    }

    internal static byte[] VerifiedPng(JsonObject data,Frame frame,Session session)
    {
        RequireSession(data,session);
        if(!frame.Bound||Text(data,"id")!=session.Id||Text(data,"file")!=frame.File||
           !Hex(frame.Sha,64)||Text(data,"sha256")!=frame.Sha||data["png"] is not JsonValue v||
           !v.TryGetValue<string>(out var encoded)||encoded.Length>16*1024*1024)throw Invalid();
        var bytes=Convert.FromBase64String(encoded);
        if(bytes.Length<33||!bytes.AsSpan(0,8).SequenceEqual(new byte[]{137,80,78,71,13,10,26,10})||
           !bytes.AsSpan(8,8).SequenceEqual(new byte[]{0,0,0,13,73,72,68,82})||
           Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(bytes))!=frame.Sha)throw Invalid();
        int w=System.Buffers.Binary.BinaryPrimitives.ReadInt32BigEndian(bytes.AsSpan(16,4));
        int h=System.Buffers.Binary.BinaryPrimitives.ReadInt32BigEndian(bytes.AsSpan(20,4));
        if(w is <640 or >3840||w*9!=h*16L)throw Invalid();
        return bytes;
    }
}

public partial class Shell
{
    bool waitingSupplyClose,finishSupplyClose;

    protected override void OnClosing(System.ComponentModel.CancelEventArgs e)
    {
        // The existing Closing handler stops the worker immediately. Raise it only once.
        if(finishSupplyClose)return;
        if(waitingSupplyClose){e.Cancel=true;return;}
        base.OnClosing(e);
        if(e.Cancel)return;
        var exit=control?.StopSupplyForClose();
        if(exit==null||exit.IsCompletedSuccessfully&&exit.Result)return;
        e.Cancel=true;
        waitingSupplyClose=true;
        IsEnabled=false;
        FinishSupplyClose(exit);
    }

    async void FinishSupplyClose(Task<bool> exit)
    {
        // Close must not re-enter the original Closing callback.
        await Task.Yield();
        bool ended;
        try{ended=await exit.WaitAsync(TimeSpan.FromSeconds(10));}
        catch(TimeoutException){ended=false;}
        waitingSupplyClose=false;
        if(ended){
            finishSupplyClose=true;
            Close();
            return;
        }
        closing=false;
        IsEnabled=true;
        if(running)poll.Start();
        Buttons();
        if(page=="records"&&!busy&&!running)Go("records");
        MessageBox.Show(this,"尚未确认补给程序已退出。窗口已保留，请稍后再次关闭。","卫戍助手",
                        MessageBoxButton.OK,MessageBoxImage.Warning);
    }

    Task<JsonObject>? listingSupply;

    // The history page requests metadata only. Re-entering it reuses an in-flight list.
    Func<JsonObject?,Task> AddSupplyReview(WrapPanel row,Button sample)
    {
        SupplyReviewData.Session[] sessions=[];
        var import=new Button{Content="导入采样",Margin=new Thickness(10,0,0,0),IsEnabled=false,
            ToolTip="选择旧版采样目录中的 sample.json，仅复制这份记录到本机。"};
        row.Children.Add(import);
        var entry=Btn("补给复核",()=>{
            if(!busy&&!running&&!closing&&row.IsLoaded&&listingSupply==null&&sessions.Length>0)OpenSupplyReview(sessions);
        });
        entry.Margin=new Thickness(10,0,0,0);
        entry.Visibility=Visibility.Collapsed;
        entry.ToolTip="仅离线查看本机采样，手动选择要分析的记录";
        row.Children.Add(entry);
        async Task<bool> Refresh(SupplyReviewData.Session? added=null,bool imported=false,JsonObject? captured=null){
            if(preview||closing||!row.IsLoaded)return false;
            sessions=[];
            entry.IsEnabled=import.IsEnabled=sample.IsEnabled=false;
            Task<JsonObject>? request=null;
            try{
                request=listingSupply??=control.ReviewSupply();
                var data=await request;
                if(closing||!row.IsLoaded)return false;
                var listed=SupplyReviewData.Sessions(data);
                if(SupplyReviewData.PendingImports(data))
                    Log("检测到导入暂存项。若导入曾中断，记录目录可能仍有截图副本。","warn");
                sessions=added==null?listed:SupplyReviewData.AfterImport(listed,added,imported);
                if(captured!=null){
                    int index=Array.FindIndex(sessions,s=>s.Valid&&s.Id==Val(captured,"folder")&&
                        s.Saved==captured["saved"]?.GetValue<int>()&&s.Reads==captured["reads"]?.GetValue<int>()&&
                        s.ElapsedMs==captured["elapsedMs"]?.GetValue<int>()&&
                        s.Partial==(Val(captured,"reads")!=Val(captured,"recorded")));
                    if(index>=0)sessions[index]=sessions[index] with {Title="本次采样 · "+sessions[index].Title};
                    else Log("本次采样未在列表中核实。请按完整采样编号核对目录，勿用旧记录替代。","warn");
                }
                entry.Visibility=sessions.Any(s=>s.Valid)?Visibility.Visible:Visibility.Collapsed;
                if(sessions.Length>0&&entry.Visibility==Visibility.Collapsed)
                    Log("补给采样记录均不完整，无法复核。请检查记录目录。","warn");
                return true;
            }catch(OperationCanceledException){
                entry.Visibility=Visibility.Collapsed;
                if(!closing&&row.IsLoaded)Log("补给列表刷新已取消，请重新打开运行记录。","warn");
            }catch(Exception){
                if(!closing&&row.IsLoaded){
                    sessions=[];entry.Visibility=Visibility.Collapsed;
                    Log("未能读取补给采样目录，请重新打开运行记录。","warn");
                }
            }finally{
                if(listingSupply==request)listingSupply=null;
                entry.IsEnabled=import.IsEnabled=sample.IsEnabled=!closing&&row.IsLoaded;
            }
            return false;
        }
        import.Click+=async (_,_)=>{
            if(preview||busy||running||closing||!Equipped||listingSupply!=null)return;
            bool started=false;
            try{
                var path=ChooseSupplyImport();
                if(path==null||closing||busy||running||!row.IsLoaded)return;
                started=busy=true;Buttons();
                import.IsEnabled=sample.IsEnabled=entry.IsEnabled=false;
                import.Content="正在导入…";
                var data=await control.ReviewSupply(importPath:path);
                if(closing||!row.IsLoaded)return;
                var (item,imported)=SupplyReviewData.ImportResult(data,SupplyReviewData.ImportId(path));
                var refreshed=await Refresh(item,imported);
                if(closing||!row.IsLoaded)return;
                var result=imported?"已导入采样":"相同采样已存在，未重复复制";
                var hint=refreshed?"请点「补给复核」，选择这份记录后再点「分析」。":"列表未能核对，请重新打开运行记录。";
                MessageBox.Show(this,$"{result}。共 {item.Saved} 张，编号 {item.Id[..8]}。\n{hint}","导入采样");
            }catch(OperationCanceledException){}
            catch(Exception error){
                if(!closing)MessageBox.Show(this,error is InvalidDataException or IOException?error.Message:
                    "无法导入，请核对本机采样目录和文件。","导入采样",MessageBoxButton.OK,MessageBoxImage.Warning);
            }finally{
                if(started){
                    busy=false;import.Content="导入采样";
                    import.IsEnabled=sample.IsEnabled=entry.IsEnabled=true;
                    if(!closing)Buttons();
                }
            }
        };
        row.Loaded+=async (_,_)=>await Refresh();
        return captured=>{
            if(captured!=null)return Refresh(captured:captured);
            // A later empty or interrupted attempt must not label an earlier sample.
            const string marker="本次采样 · ";
            for(int i=0;i<sessions.Length;i++){
                var s=sessions[i];
                if(s.Title.StartsWith(marker,StringComparison.Ordinal))
                    sessions[i]=s with {Title=s.Title[marker.Length..]};
            }
            return Task.CompletedTask;
        };
    }

    static System.Windows.Media.Imaging.BitmapSource DecodeSupply(JsonObject data,SupplyReviewData.Frame frame,SupplyReviewData.Session session)
    {
        using var input=new MemoryStream(SupplyReviewData.VerifiedPng(data,frame,session),false);
        var png=new System.Windows.Media.Imaging.PngBitmapDecoder(input,
            System.Windows.Media.Imaging.BitmapCreateOptions.IgnoreColorProfile,
            System.Windows.Media.Imaging.BitmapCacheOption.OnLoad);
        var image=png.Frames.Single();
        image.Freeze();
        return image;
    }

    void OpenSupplyReview(SupplyReviewData.Session[] sessions)
    {
        var body=new DockPanel();
        var back=Btn("返回运行记录",()=>Go("records"),"Link");
        var header=new StackPanel();
        DockPanel.SetDock(header,Dock.Top);body.Children.Add(header);
        header.Children.Add(Label("仅离线复核本机采样，不连接设备。请按截图核对，不判断是否轮到本人或道具是否到账。",12,false,"Muted"));
        var actions=new DockPanel{Margin=new Thickness(0,10,0,0)};
        var chooser=new ComboBox{MaxDropDownHeight=300};
        chooser.Items.Add(new ComboBoxItem{Content="请选择采样会话",IsEnabled=false});
        foreach(var item in sessions)chooser.Items.Add(new ComboBoxItem{Content=item.Title,Tag=item,ToolTip=item.Id});
        System.Windows.Automation.AutomationProperties.SetName(chooser,"补给采样会话");
        var analyze=new Button{Content="分析",MinWidth=64,Margin=new Thickness(8,0,0,0),
            ToolTip="快速抽检最多 14 张，优先核对疑似确认提示。可能漏帧，完整核对请用「逐帧分析」。"};
        var scanAll=new Button{Content="逐帧分析",MinWidth=88,Margin=new Thickness(6,0,0,0),
            ToolTip="离线识别该会话的全部已保存截图，最多 90 张，慢速设备最长等待 30 分钟，可随时停止。"};
        var show=new Button{Content="查看截图",Margin=new Thickness(10,0,0,0),IsEnabled=false};
        DockPanel.SetDock(show,Dock.Right);actions.Children.Add(show);
        DockPanel.SetDock(scanAll,Dock.Right);actions.Children.Add(scanAll);
        DockPanel.SetDock(analyze,Dock.Right);actions.Children.Add(analyze);
        actions.Children.Add(chooser);
        header.Children.Add(actions);
        var status=Label("",12,false,"Muted",6);
        header.Children.Add(status);
        header.Children.Add(Divider(9));
        var rail=new DockPanel{Width=260,Margin=new Thickness(0,0,14,0)};
        DockPanel.SetDock(rail,Dock.Left);body.Children.Add(rail);
        var next=new Button{Content="下一处待查",IsEnabled=false,Margin=new Thickness(0,0,0,6),
            ToolTip="按采样顺序跳转到待核对的画面。只选中记录，不读取截图。"};
        DockPanel.SetDock(next,Dock.Top);rail.Children.Add(next);
        var pager=new DockPanel{Margin=new Thickness(0,6,0,0)};
        var previous=new Button{Content="上一张",IsEnabled=false,ToolTip="核验并显示上一张保存的截图，包含未抽检画面。"};
        var following=new Button{Content="下一张",IsEnabled=false,ToolTip="核验并显示下一张保存的截图，包含未抽检画面。"};
        var position=Label("逐帧复核",12,false,"Muted");
        position.HorizontalAlignment=HorizontalAlignment.Center;
        position.VerticalAlignment=VerticalAlignment.Center;
        DockPanel.SetDock(previous,Dock.Left);pager.Children.Add(previous);
        DockPanel.SetDock(following,Dock.Right);pager.Children.Add(following);
        pager.Children.Add(position);
        DockPanel.SetDock(pager,Dock.Bottom);rail.Children.Add(pager);
        var timeline=new ListBox();
        System.Windows.Automation.AutomationProperties.SetName(timeline,"按采样顺序排列的画面");
        rail.Children.Add(timeline);
        var area=new DockPanel();
        body.Children.Add(area);
        var caption=new DockPanel{Margin=new Thickness(0,0,0,5)};
        DockPanel.SetDock(caption,Dock.Top);area.Children.Add(caption);
        var slots=Label("截图核对",13,true);
        var zoom=new Button{Content="原始大小",Style=(Style)FindResource("Link"),IsEnabled=false};
        DockPanel.SetDock(zoom,Dock.Right);caption.Children.Add(zoom);caption.Children.Add(slots);
        var timing=Label("",12,false,"Muted",6);
        timing.MinHeight=26;timing.VerticalAlignment=VerticalAlignment.Center;
        DockPanel.SetDock(timing,Dock.Bottom);area.Children.Add(timing);
        var photo=new Image{Stretch=System.Windows.Media.Stretch.Uniform};
        var viewer=new ScrollViewer{Content=photo};
        var hint=Label("",13,false,"Muted");
        hint.HorizontalAlignment=HorizontalAlignment.Center;
        var stage=new Grid();
        stage.SetResourceReference(Panel.BackgroundProperty,"Panel");
        stage.Children.Add(viewer);stage.Children.Add(hint);
        area.Children.Add(stage);
        bool cancelled=false;
        Button? stopButton=null;
        long revision=0;
        var summary="";
        SupplyReviewData.Result? review=null;
        SupplyReviewData.Frame? Current()=>(timeline.SelectedItem as ListBoxItem)?.Tag as SupplyReviewData.Frame;
        bool CanPage()=>!busy&&!closing&&!running&&photo.Source!=null&&
            review?.Matches(Selected(),timeline.SelectedIndex,Current())==true;
        void UpdateActions(){
            int index=timeline.SelectedIndex;
            int pos=review?.NextFocus(index)??-1;
            next.IsEnabled=!busy&&pos>=0&&pos!=index;
            next.Content=pos<0?(review==null?"下一处待查":"暂无定位标记"):
                         pos==index?"已选中标记帧":
                         pos<index?"回到首处待查":"下一处待查";
            show.IsEnabled=!busy&&photo.Source==null&&review?.Matches(Selected(),index,Current())==true;
            previous.IsEnabled=CanPage()&&review!.Adjacent(index,-1)>=0;
            following.IsEnabled=CanPage()&&review!.Adjacent(index,1)>=0;
            position.Text=review==null||index<0?"逐帧复核":$"{index+1} / {review.Frames.Length}";
            timing.Text=review?.Timing(index)??"";
        }
        SupplyReviewData.Session? Selected()=>(chooser.SelectedItem as ComboBoxItem)?.Tag as SupplyReviewData.Session;
        void Zoom(bool full){
            var bars=full?ScrollBarVisibility.Auto:ScrollBarVisibility.Disabled;
            viewer.HorizontalScrollBarVisibility=viewer.VerticalScrollBarVisibility=bars;
            photo.Stretch=full?System.Windows.Media.Stretch.None:System.Windows.Media.Stretch.Uniform;
            zoom.Content=full?"适应窗口":"原始大小";
            viewer.ScrollToHome();
        }
        void ResetPhoto(){
            revision++;
            photo.Source=null;zoom.IsEnabled=false;Zoom(false);
            hint.Visibility=Visibility.Visible;
            var selected=Current();
            slots.Text=selected?.Slots??"截图核对";
            hint.Text=selected==null?"分析后选择画面，再点「查看截图」。":
                      !selected.Bound?"会话编号不符，无法打开。":"点「查看截图」后可逐帧翻页。";
            UpdateActions();
        }
        void SelectSession(){
            review=null;timeline.Items.Clear();ResetPhoto();
            analyze.IsEnabled=scanAll.IsEnabled=!busy&&Selected()?.Valid==true;
            status.Text=Selected()?.Valid==false?"这份记录不完整，请选择其他会话。":"「分析」抽检最多 14 张，「逐帧分析」检查所选会话的全部已保存截图。";
        }
        async Task Run(bool picture,bool allFrames=false){
            if(closing||running||Selected() is not {Valid:true} session)return;
            var action=allFrames?scanAll:analyze;
            if(busy){
                if(!picture&&!cancelled&&ReferenceEquals(action,stopButton)){
                    cancelled=true;action.IsEnabled=false;action.Content="正在停止";control.StopReview();
                }
                return;
            }
            var frame=Current();
            if(picture&&review?.Matches(session,timeline.SelectedIndex,frame)!=true)return;
            if(!picture){review=null;timeline.Items.Clear();ResetPhoto();}
            long request=revision;
            bool Stale()=>cancelled||closing||!body.IsLoaded||request!=revision||!ReferenceEquals(Selected(),session)||
                picture&&(review?.Matches(session,timeline.SelectedIndex,frame)!=true||!ReferenceEquals(Current(),frame));
            busy=true;cancelled=false;Buttons();
            back.IsEnabled=chooser.IsEnabled=timeline.IsEnabled=false;
            UpdateActions();
            stopButton=action;
            analyze.IsEnabled=!allFrames;scanAll.IsEnabled=allFrames;
            action.Content="停止";
            status.Text=picture?"正在核验选中的截图…":allFrames?
                $"正在逐帧分析 {session.Saved} 张已保存截图，限时 30 分钟，可随时停止。":"正在离线分析，通常需要 10 至 30 秒…";
            try{
                if(picture){
                    hint.Text="正在核验原图…";
                    var image=await control.ReviewSupply(session.Id,frame!.File,frame.Sha);
                    if(Stale())return;
                    var decoded=await Task.Run(()=>DecodeSupply(image,frame,session));
                    if(Stale())return;
                    photo.Source=decoded;hint.Visibility=Visibility.Collapsed;zoom.IsEnabled=true;
                    status.Text=summary;
                }else{
                    var data=await control.ReviewSupply(session.Id,allFramesManifest:allFrames?session.Manifest:null);
                    if(Stale())return;
                    var result=SupplyReviewData.Parse(data,session,allFrames);
                    foreach(var item in result.Frames){
                        var mark=item.Focus.Length==0?"":"\n待查 · "+item.Focus;
                        timeline.Items.Add(new ListBoxItem{Tag=item,Content=item.Line+"\n"+item.Slots+mark,Padding=new Thickness(7,5,5,5)});
                    }
                    review=result;
                    status.Text=summary=result.Summary;
                    hint.Text="请选择左侧画面，再点「查看截图」。";
                }
            }catch(OperationCanceledException){cancelled=true;}
            catch(Exception error){
                cancelled=false;
                if(Stale())return;
                status.Text=error is IOException or InvalidDataException?error.Message:picture?"截图无法核验，请重新分析。":"无法核对这份记录，请换一份重试。";
                if(picture)ResetPhoto();
            }finally{
                stopButton=null;
                busy=false;
                if(!closing){
                    Buttons();
                    if(cancelled&&request==revision&&body.IsLoaded){
                        status.Text=picture?"已停止读取截图。":allFrames?"已停止逐帧分析。":"已停止分析。";
                        if(picture)ResetPhoto();
                    }
                    analyze.Content="分析";
                    scanAll.Content="逐帧分析";
                    chooser.IsEnabled=back.IsEnabled=timeline.IsEnabled=true;
                    analyze.IsEnabled=scanAll.IsEnabled=Selected()?.Valid==true;
                    UpdateActions();
                }
            }
        }
        async Task PageImage(int step){
            if(!CanPage()||review==null)return;
            int pos=review.Adjacent(timeline.SelectedIndex,step);
            if(pos<0||pos>=timeline.Items.Count)return;
            timeline.SelectedIndex=pos;
            if(timeline.SelectedIndex!=pos||!review.Matches(Selected(),pos,Current()))return;
            timeline.ScrollIntoView(timeline.Items[pos]);
            await Run(true);
        }
        previous.Click+=async (_,_)=>await PageImage(-1);
        following.Click+=async (_,_)=>await PageImage(1);
        chooser.SelectionChanged+=(_,_)=>SelectSession();
        timeline.SelectionChanged+=(_,_)=>ResetPhoto();
        next.Click+=(_,_)=>{
            if(busy||running||closing||review==null)return;
            int pos=review.NextFocus(timeline.SelectedIndex);
            if(pos<0||pos>=timeline.Items.Count)return;
            timeline.SelectedIndex=pos;
            timeline.ScrollIntoView(timeline.Items[pos]);
        };
        zoom.Click+=(_,_)=>Zoom(photo.Stretch!=System.Windows.Media.Stretch.None);
        analyze.Click+=async (_,_)=>await Run(false);
        scanAll.Click+=async (_,_)=>await Run(false,true);
        show.Click+=async (_,_)=>await Run(true);
        chooser.SelectedIndex=0;
        Other.Children.Clear();
        Page("补给复核",body,back);
    }
}
