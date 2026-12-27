using System;
using System.IO;
using System.Text.Json.Nodes;

namespace ArkAuto;

// Keep authorization scoped to the exact file shown before the dialog.
// An absent marker is also a distinct decision. No token reaches a worker.
internal static class StopPermit
{
    const string Changed = "停止标记已变化或无法核实，未启动任务。请重新读取本局并确认。";

    internal static JsonObject Snapshot(Func<string,string> marker)
    {
        var result=new JsonObject();
        foreach(var device in new[]{"pc","adb"}) {
            string? version;
            try { version=StopIdentity.Read(marker(device)); }
            catch(Exception e) when(e is IOException or UnauthorizedAccessException) {
                // Keep status/Stop available even if a different process holds a marker.
                version="";
            }
            result[device]=version!=null;
            result[device+"Version"]=version;
        }
        return result;
    }

    static string? Read(string file)
    {
        try { return StopIdentity.Read(file); }
        catch(Exception e) when(e is IOException or UnauthorizedAccessException) {
            throw new InvalidOperationException(Changed,e);
        }
    }

    internal static string? Approved(string marker, JsonObject options)
    {
        string? version=Read(marker);
        bool unlock=options["unlock"]?.GetValue<bool>()==true;
        string expected=options["stopVersion"]?.GetValue<string>()??"";
        if(unlock!=(version!=null)||expected!=(version??"")||unlock&&expected.Length==0)
            throw new InvalidOperationException(Changed);
        return version;
    }

    internal static void BeforeLaunch(string marker,string dir,string? approved)
    {
        if(Read(Path.Combine(dir,"prior-stop"))!=approved||Read(marker)!=null)
            throw new InvalidOperationException(Changed);
    }
}
