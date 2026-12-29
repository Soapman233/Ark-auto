using System.Diagnostics;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace ArkAuto;

internal static partial class Recovery
{
    // A UI can outlive its package directory. This is a non-blocking
    // preflight only. The worker owns the exclusive handle through shutdown.
    private static IEnumerable<string> LocalRuntimes()
    {
        using var current=Process.GetCurrentProcess();
        foreach(var python in Process.GetProcessesByName("python")){
            string? image=null;
            using(python){
                try {
                    if(python.SessionId==current.SessionId)image=python.MainModule?.FileName;
                } catch(Exception ex) when(ex is InvalidOperationException or System.ComponentModel.Win32Exception){
                    // Exited or not accessible. Never identify a worker by its name alone.
                }
            }
            if(image!=null)yield return image;
        }
    }

    internal static void CheckWorkerAvailable(string? localAppData=null,IEnumerable<string>? runtimes=null)
    {
        var home=localAppData??Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        if(!Path.IsPathFullyQualified(home))
            throw new InvalidOperationException("无法定位用户任务目录，未开始接管。");
        try {
            var folder=Directory.CreateDirectory(Path.Combine(home,"ArkAuto"));
            using var guard=File.Open(Path.Combine(folder.FullName,"worker.lock"),
                                      FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None);
            // Older portable builds only know the lock beside their runtime.
            // Probe that file, not the command line or the user's game data.
            const string suffix=@"\.runtime\ark-full\ArkHarness\runtime\python.exe";
            foreach(var image in runtimes??LocalRuntimes()){
                if(!Path.IsPathFullyQualified(image)||!image.EndsWith(suffix,StringComparison.OrdinalIgnoreCase))continue;
                var path=Path.Combine(image[..^suffix.Length],"runs/desktop/worker.lock");
                if(File.Exists(path)){
                    using var prior=File.Open(path,FileMode.Open,FileAccess.Read,FileShare.None);
                }
            }
        } catch(IOException ex) when((ex.HResult & 0xffff) is 32 or 33) {
            throw new InvalidOperationException("另一任务尚未退出。请先在原窗口停止任务，退出后重新读取本局。",ex);
        } catch(Exception ex) when(ex is IOException or UnauthorizedAccessException) {
            throw new InvalidOperationException("无法核对任务锁，请检查用户目录的读写权限。",ex);
        }
    }

    internal static void BindOwner(JsonObject request)
    {
        using var process=Process.GetCurrentProcess();
        request["ownerPid"]=process.Id;
        request["ownerCreatedUtcFileTime"]=process.StartTime.ToUniversalTime().ToFileTimeUtc();
    }

    // Do not label another session's receipt as ours when adding UI fields.
    internal static JsonObject CheckSession(JsonObject status,string expected)
    {
        if(status.Count==0||status["session"] is JsonValue id&&
            id.TryGetValue<string>(out var actual)&&actual==expected)return status;
        return new JsonObject{["state"]="unknown",["session"]=expected,["unverified"]=true,
            ["message"]="无法核对运行记录的任务编号，请核对原窗口与本局记录。"};
    }

    internal static JsonObject CheckHistory(JsonObject status,JsonObject request,string session)
    {
        status=CheckSession(status,session);
        // A history error has no successful exit receipt to bind it. Do this
        // before merging any request fields into the history row.
        if(status.ContainsKey("readyInterruption")&&
           (request["runId"] is not JsonValue run||!run.TryGetValue<string>(out var id)||
            id==null||!Regex.IsMatch(id,@"\A[0-9a-f]{32}\z")||
            !session.EndsWith("-"+id[..6],StringComparison.Ordinal)||
            !JsonNode.DeepEquals(status["runId"],run)||
            status["readyInterruption"] is not JsonObject info||
            request["modeId"] is JsonValue m&&m.ToString().Length>0&&!JsonNode.DeepEquals(info["mode"],m)||
            !new[]{"device","mode","clientVersion","buildId"}.All(k=>status[k]!=null)))
            return new JsonObject{["session"]=session,["state"]="unknown",["unverified"]=true,
                ["message"]="就绪记录与启动任务不一致，请核对原始记录。"};
        // Check the actual receipt before the view adds request metadata. Earlier
        // start errors can lack optional fields, a completion must carry its own.
        foreach(var key in new[]{"device","mode","clientVersion","buildId"}){
            if(status[key]==null&&status["state"]?.ToString()!="done")continue;
            if(status[key] is JsonValue value&&value.TryGetValue<string>(out var actual)&&
                !string.IsNullOrWhiteSpace(actual)&&JsonNode.DeepEquals(status[key],request[key]))continue;
            return new JsonObject{["session"]=session,["state"]="unknown",["unverified"]=true,
                ["message"]="运行回执与启动信息不一致，请核对设备和版本。"};
        }
        // Older shells synthesized this specific row on exit without a receipt.
        // Correct the history view only, preserving the original file for audit.
        if(status["state"]?.ToString()=="stopped"&&status["message"]?.ToString()=="已按请求停止。"&&
           status["recoveredAt"]!=null&&status["stopReason"]==null){
            status["state"]="interrupted";
            status["message"]="控制进程已退出，未收到停止回执。请核对本局记录。";
        }
        return status;
    }

    public static string Marker(string root,string device)=>Path.Combine(root,".runtime",device=="pc"?"STOP-PC":"STOP-MUMU");
    public static IEnumerable<string> Sessions(string runs)=>Directory
        .EnumerateDirectories(runs,"*",new EnumerationOptions{AttributesToSkip=FileAttributes.ReparsePoint})
        .Where(d=>Regex.IsMatch(Path.GetFileName(d),@"^\d{8}-\d{6}-[a-z0-9]+$")).OrderDescending();

    public static void Restore(string dir,string marker)
    {
        var saved=Path.Combine(dir,"prior-stop");
        if(!File.Exists(saved))return;
        // A newer stop request takes precedence over the one temporarily held for this run.
        File.Move(saved,File.Exists(marker)?saved+".superseded":marker);
    }

    public static void Interrupt(string dir,JsonObject status)
    {
        if(status["state"]?.ToString() is not (null or "starting" or "running"))return;
        var path=Path.Combine(dir,"status.json");
        status["session"]??=Path.GetFileName(dir);
        // Never infer a stop receipt from UI intent or a successful transport write.
        status["state"]="interrupted";
        status["message"]="控制进程已退出，未收到结算回执。";
        status["recoveredAt"]=DateTimeOffset.Now.ToString("O");
        // Keep the worker timestamp, round and receipt counts as the last observation.
        var temp=path+".recover";
        File.WriteAllText(temp,status.ToJsonString());
        if(File.Exists(path))File.Replace(temp,path,Path.Combine(dir,"last-observation.json"));
        else File.Move(temp,path);
    }

    static bool Alive(int pid,DateTime stamp)
    {
        try {
            using var process=Process.GetProcessById(pid);
            // A reused PID on the next boot is not the process that wrote this file.
            return process.StartTime.ToUniversalTime()<=stamp.AddSeconds(1);
        } catch(ArgumentException) {return false;}
        catch(Exception e) when(e is InvalidOperationException or System.ComponentModel.Win32Exception) {return true;}
    }

    // Called only from the single-instance UI before any worker launch, never during polling.
    public static bool Reconcile(string root,Func<int,DateTime,bool>? alive=null)
    {
        var runs=Path.Combine(root,"runs/desktop");
        if(!Directory.Exists(runs))return true;
        alive??=Alive;
        try {
            var path=Path.Combine(runs,"worker.lock");
            using var guard=File.Exists(path)?File.Open(path,FileMode.Open,FileAccess.Read,FileShare.None):null;
            foreach(var dir in Sessions(runs)){
                var saved=File.Exists(Path.Combine(dir,"prior-stop"));
                var file=Path.Combine(dir,"status.json");
                var request=Path.Combine(dir,"request.json");
                try {
                    var status=File.Exists(file)?JsonNode.Parse(File.ReadAllText(file)) as JsonObject:new JsonObject();
                    if(!saved&&status?["state"]?.ToString() is not ("starting" or "running"))continue;
                    if(!File.Exists(request)||status==null){
                        if(saved)return false;
                        continue;
                    }
                    var req=JsonNode.Parse(File.ReadAllText(request)) as JsonObject;
                    var device=req?["device"]?.ToString();
                    var id=Path.GetFileName(dir);
                    int pid=0;
                    if(device is not ("pc" or "adb")||req!["session"]?.ToString()!=id||
                       status["session"]!=null&&status["session"]!.ToString()!=id||
                       !int.TryParse(req["ownerPid"]?.ToString(),out var owner)||owner<=0||
                       status["pid"]!=null&&(!int.TryParse(status["pid"]!.ToString(),out pid)||pid<=0)){
                        if(saved)return false;
                        continue;
                    }
                    if(alive(owner,File.GetLastWriteTimeUtc(request))||
                       pid>0&&alive(pid,File.GetLastWriteTimeUtc(file)))return false;
                    if(saved)Restore(dir,Marker(root,device));
                    Interrupt(dir,status);
                } catch(JsonException) {
                    if(saved)return false;
                }
            }
            return true;
        } catch(Exception e) when(e is IOException or UnauthorizedAccessException) {return false;}
    }
}
