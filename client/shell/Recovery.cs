using System.Diagnostics;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace ArkAuto;

internal static partial class Recovery
{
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

    public static void Interrupt(string dir,JsonObject status,bool stopped=false)
    {
        if(status["state"]?.ToString() is not (null or "starting" or "running"))return;
        var path=Path.Combine(dir,"status.json");
        status["state"]=stopped?"stopped":"interrupted";
        status["message"]=stopped?"已按请求停止。":"控制进程已退出，未收到结算回执。";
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
