using System;
using System.IO;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace ArkAuto;

// The choice lives only in the owning desktop process and expires with its worker.
// It is never restored from request.json, preferences, screenshots or the history list.
internal sealed class SupplyHandoff
{
    internal readonly string Session;
    readonly string version,build;
    readonly int pid;
    readonly string? markerVersion;
    long observed;
    bool consumed;

    static bool Is<T>(JsonObject row,string key,T value) where T:notnull =>
        row[key] is JsonValue node&&node.TryGetValue<T>(out var actual)&&value.Equals(actual);

    SupplyHandoff(string session,string client,string buildId,int worker,string? marker)
        =>(Session,version,build,pid,markerVersion)=(session,client,buildId,worker,marker);

    internal static SupplyHandoff? Arm(bool consent,JsonObject request,int pid,string? marker)
    {
        if(!consent||pid<=0||marker==""||!Is(request,"start","jointBriefing")||
           !Is(request,"device","adb")||!Is(request,"token","127.0.0.1:16384")||!Is(request,"mode","joint")||
           request["session"] is not JsonValue id||!id.TryGetValue<string>(out var session)||
           !Regex.IsMatch(session,@"\A[0-9]{8}-[0-9]{6}-[0-9a-f]{6}\z")||
           request["clientVersion"] is not JsonValue v||!v.TryGetValue<string>(out var client)||
           request["buildId"] is not JsonValue b||!b.TryGetValue<string>(out var build)||
           string.IsNullOrWhiteSpace(client)||string.IsNullOrWhiteSpace(build))return null;
        return new(session,client,build,pid,marker);
    }

    // An approved marker is parked during the run and restored before the exit
    // snapshot. A stop seen even once invalidates this run's permission.
    internal void ObserveStops(JsonObject locks,bool active,string run)
    {
        if(consumed)return;
        var expected=active?null:markerVersion;
        if(!Is(locks,"adb",expected!=null)||!locks.ContainsKey("adbVersion")||
           (expected==null?locks["adbVersion"]!=null:!Is(locks,"adbVersion",expected))){
            consumed=true;
            return;
        }
        try { consumed=StopIdentity.Read(Path.Combine(run,"STOP"))!=null; }
        catch(Exception e) when(e is IOException or UnauthorizedAccessException){consumed=true;}
    }

    // The observed time is the original equipment stop, not the last status poll.
    bool Fresh(long now)=>observed>0&&now>=observed&&now-observed<=8000;

    internal bool Take(JsonObject row,long now)
    {
        if(consumed)return false;
        consumed=true;
        if(!Is(row,"session",Session)||!Is(row,"pid",pid)||!Is(row,"active",false)||
           !Is(row,"clientVersion",version)||!Is(row,"buildId",build)||!Is(row,"state","error")||
           !Is(row,"start","jointBriefing")||!Is(row,"waitingBriefing",false)||!Is(row,"device","adb")||
           !Is(row,"mode","joint")||!Is(row,"modeId","mode_multi_funny")||row.ContainsKey("unverified")||
           row.ContainsKey("stopReason")||row.ContainsKey("outcome")||row.ContainsKey("recoveredAt")||
           !Is(row,"supplyPicks",0)||!Is(row,"supplyHandoffs",0)||
           row["commander"] is not JsonValue c||!c.TryGetValue<string>(out var band)||string.IsNullOrWhiteSpace(band)||
           row["message"] is not JsonValue m||!m.TryGetValue<string>(out var text)||
           !(text=="道具补给未核实本人回合，未点击，请手动接手选择并确认到账"||
             Regex.IsMatch(text,@"\A道具补给由队友决策中，已占 [0-3] 格，余 (?:[1-9]|[12][0-9]|30) 秒。尚未验证本人确认页，请接手\z"))||
           row["equipmentStopMs"] is not JsonValue t||!t.TryGetValue<long>(out var timestamp))return false;
        if(timestamp<=0||timestamp>now||now-timestamp>8000)return false;
        observed=timestamp;
        return true;
    }

    internal void Verify(string root)
    {
        var run=Path.Combine(root,"runs","desktop",Session);
        if(!Directory.Exists(run)||StopIdentity.Read(Path.Combine(run,"STOP"))!=null||
           StopIdentity.Read(Path.Combine(run,"prior-stop"))!=null||
           StopIdentity.Read(Path.Combine(run,"prior-stop.superseded"))!=null||
           StopIdentity.Read(Path.Combine(root,".runtime","STOP-MUMU"))!=markerVersion)
            throw new IOException("停止标记或任务已变化，已取消交接采样。");
        if(!Fresh(DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()))
            throw new IOException("补给回执已过期，已取消交接采样。");
    }
}
