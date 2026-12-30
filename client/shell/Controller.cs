using System.Diagnostics;
using System.Security.Cryptography;
using System.Windows;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace ArkAuto;

internal sealed partial class Controller
{
    readonly string root, runs, python;
    readonly Window window;
    readonly bool smoke;
    readonly JsonArray styles;
    readonly JsonObject pool;
    JsonObject? verified;
    long seen;
    long pcProbeTick;
    [System.Runtime.InteropServices.DllImport("kernel32.dll")]
    internal static extern long GetTickCount64();
    Process? worker;
    SupplyHandoff? pendingCapture;
    string? session, lockFile, requestedAlpha, activeRunId;
    bool stopping, stopWriteUnconfirmed, exitWriteFailed, probing, launching, briefing;
    internal bool CatalogOnly { get; }
    internal static bool HasPool(string root)=>File.Exists(Path.Combine(root,"client/data/pool.json"));
    internal const string JointToken="127.0.0.1:16384";
    internal bool Squad10Ready { get; }
    internal bool AllianceReady { get; }
    internal const string AllianceHash="ed9bdf7ddafaa003a0aba0d979d1e9955be89d27f122527082e68c65a0389f7d";
    internal JsonArray AllianceRows { get; }=new();
    public Controller(string root, Window window, bool smoke)
    {
        this.root=root;
        this.window=window;
        this.smoke=smoke;
        runs=Path.Combine(root,smoke?".runtime/native-preview/runs":"runs/desktop");
        python=Path.Combine(root,".runtime/ark-full/ArkHarness/runtime/python.exe");
        styles=Data("styles").AsArray();
        CatalogOnly=!HasPool(root);
        if(CatalogOnly&&Program.HasEngine(root))
            throw new InvalidDataException("本地引擎缺少 client/data/pool.json。请恢复同版本的完整卡池后再启动。");
        pool=CatalogOnly?new JsonObject():Data("pool").AsObject();
        Squad10Ready=Equipped&&SquadFiles();
        AllianceReady=Equipped&&AllianceFiles();
        if(AllianceReady){
            try{
                var report=Data("alliance-13-report");
                if(report["model"]?.ToString()==AllianceHash&&report["offline"]?.GetValue<bool>()==true&&
                    report["live"]?.GetValue<bool>()==false&&report["styles"] is JsonArray {Count:13} rows)
                    AllianceRows=rows;
            }catch(Exception e) when(e is IOException or System.Text.Json.JsonException or InvalidOperationException or UnauthorizedAccessException){}
        }
        if(!smoke&&!CatalogOnly)Recovery.Reconcile(root);
    }
    bool AllianceFiles()
    {
        try{
            using var stream=File.OpenRead(Path.Combine(root,"client/data/alliance-13.json"));
            if(Convert.ToHexStringLower(SHA256.HashData(stream))!=AllianceHash)return false;
            stream.Position=0;
            var profile=JsonNode.Parse(stream)!;
            foreach(var (part,field) in new[]{("client/data/styles.json","catalogSha256"),("tools/desktop_alliance.mjs","proposalSha256")}){
                using var source=File.OpenRead(Path.Combine(root,part));
                if(profile[field]?.ToString()!=Convert.ToHexStringLower(SHA256.HashData(source)))return false;
            }
            return true;
        }catch(Exception ex) when(ex is IOException or UnauthorizedAccessException){return false;}
    }
    internal bool AllianceAvailable(JsonObject? match) =>
        AllianceReady&&match?["mode"]?.ToString()=="joint"&&match["modeId"]?.ToString()=="mode_multi_abyss"&&
        match["commander"]?.ToString()=="band_bonus"&&match["stageId"]?.ToString() is {Length:>0}&&
        match["round"]?.GetValue<int>() is >=1 and <=15&&match["ready"]?.GetValue<bool>()==true&&
        match["replay"]?.GetValue<bool>()!=true&&match["guidance"]==null;
    bool SquadFiles()
    {
        if(!new[]{"desktop_squad.py","desktop_squad.mjs","desktop_squad_rules.mjs"}
            .All(file=>File.Exists(Path.Combine(root,"tools",file))))return false;
        try {
            using var model=File.OpenRead(Path.Combine(root,"client/data/lab/model.json"));
            return Convert.ToHexStringLower(SHA256.HashData(model))==SupplyHandoff.Squad10Hash;
        }catch(Exception ex) when(ex is IOException or UnauthorizedAccessException){return false;}
    }
    internal string Squad10Issue(string style,JsonObject? match)
    {
        if(!Squad10Ready)return "本地缺少接入组件或 squad-10 权重校验失败。";
        if(match?["mode"]?.ToString()!="joint"||match["ready"]?.GetValue<bool>()!=true||
            match["replay"]?.GetValue<bool>()==true||match["guidance"]!=null)
            return "需要先读取联合模拟整备页。";
        var mode=match["modeId"]?.ToString();
        if(mode is not ("mode_multi_funny" or "mode_multi_normal"))return "仅支持标准模拟和险境模拟。";
        bool standard=mode=="mode_multi_funny";
        if(style!=(standard?"leithanien":"court"))
            return standard?"标准模拟需选择莱塔尼亚精灵。":"险境模拟需选择复奏四合院。";
        if(match["commander"]?.ToString()!=(standard?"band_jesica":"band_bonus"))
            return standard?"当前未识别到指挥官杰西卡。":"当前未识别到指挥官复奏。";
        return "";
    }
    void BindSquad10(JsonObject p, JsonObject req, JsonObject match)
    {
        if(p["squad10"]?.GetValue<bool>()!=true)return;
        var issue=Squad10Issue(req["style"]!.ToString(),match);
        if(issue.Length!=0)throw new InvalidOperationException(issue);
        if(!SquadFiles())throw new InvalidOperationException("squad-10 组件或权重已变化，请重新打开客户端。");
        req["squad10"]=true;
    }
    JsonNode Data(string name)=>JsonNode.Parse(File.ReadAllText(Path.Combine(root,"client/data",name+".json")))!;
    static JsonNode? Read(string path)
    {
        try {
            var node=File.Exists(path)?JsonNode.Parse(File.ReadAllText(path)):null;
            // Force top-level duplicate detection before issuing a status or history view.
            if(node is JsonObject record)_=record.Count;
            return node;
        }
        catch(Exception e) when(e is IOException or UnauthorizedAccessException or JsonException or ArgumentException) {return null;}
    }
    static void Save(string path,JsonNode data)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var temp=path+".tmp";
        File.WriteAllText(temp,data.ToJsonString(new JsonSerializerOptions {
            WriteIndented=true,Encoder=System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
            TypeInfoResolver=new System.Text.Json.Serialization.Metadata.DefaultJsonTypeInfoResolver()
        }));
        File.Move(temp,path,true);
    }
    JsonObject Style(string id)=>styles.SingleOrDefault(s=>s?["id"]?.ToString()==id)?.AsObject()??throw new Exception("未找到所选流派。");
    string Marker(string device)=>Recovery.Marker(smoke?runs:root,device);
    JsonObject Locks()
    {
        var locks=StopPermit.Snapshot(Marker);
        pendingCapture?.ObserveStops(locks,worker!=null,RunDir);
        return locks;
    }
    string TrainingPath=>Path.Combine(runs,"training-candidates.json");
    JsonArray Candidates()=>Read(TrainingPath)?.AsArray()??new();
    string RunDir=>Path.Combine(runs,session!);
    static bool ValidTarget(string device,string token)=>device switch {
        "pc"=>Regex.IsMatch(token,@"^[1-9]\d{0,12}:[1-9]\d{0,10}$"),
        "adb"=>Regex.IsMatch(token,@"^127\.0\.0\.1:[1-9]\d{0,4}$")&&int.Parse(token.Split(':')[1])<=65535,
        _=>false
    };
    bool Equipped=>!CatalogOnly&&HasPool(root)&&Program.HasEngine(root);
    static string Launcher(string device)=>device switch {
        "pc"=>Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"Hypergryph Launcher","Launcher.exe"),
        "adb"=>@"C:\MuMu\nx_main\MuMuNxMain.exe",
        _=>throw new Exception("未知的设备类型。")
    };
    public async Task<JsonNode?> Request(string action,JsonObject p)
    {
        if(CatalogOnly){
            if(action=="init")return new JsonObject {
                ["catalogOnly"]=true,["equipped"]=false,["pool"]=new JsonObject(),["styles"]=styles.DeepClone()
            };
            if(action!="source")throw new InvalidOperationException("只读流派库不支持此操作。");
        }
        string Get(string field)=>p[field]?.GetValue<string>()??"";
        switch(action)
        {
            case "init":return new JsonObject {
                ["pool"]=pool.DeepClone(),["styles"]=styles.DeepClone(),["examples"]=Data("examples"),
                ["candidates"]=Candidates(),["locks"]=Locks(),["equipped"]=Equipped,["records"]=History()
            };
            case "launcher":
                if(smoke||probing||launching||worker!=null)throw new Exception("请先停止当前任务。");
                var path=Launcher(Get("device"));
                if(!File.Exists(path))throw new Exception("未找到本机启动器，请手动打开游戏。");
                Process.Start(new ProcessStartInfo(path) {
                    UseShellExecute=true,WorkingDirectory=Path.GetDirectoryName(path)!,
                    Arguments=Get("device")=="pc"?"--game=Arknights --reason=4":"--from-shortcut"
                });
                return null;
            case "list":
            case "probe":
            case "image":
                if(smoke||worker!=null||probing||launching)throw new Exception("当前无法读取设备。");
                probing=true;
                verified=null;
                try {
                    if(action=="image"){
                        var file=Get("path");
                        if(!Path.IsPathFullyQualified(file)||!Regex.IsMatch(file,@"^[a-zA-Z]:[\\/].+\.(?:png|jpe?g)$",RegexOptions.IgnoreCase)
                            ||!File.Exists(file)||new FileInfo(file).Length>32*1024*1024)
                            throw new InvalidOperationException("请选择本机不超过 32 MB 的 PNG 或 JPG 游戏截图。");
                        var frame=await Probe(["--image",file]);
                        frame["source"]="image";frame["replay"]=true;frame["ready"]=false;
                        return frame;
                    }
                    var device=Get("device"); var token=Get("token");
                    if(action=="probe"&&!ValidTarget(device,token))throw new Exception("请选择官方 PC 窗口或填写本机 ADB 端口。");
                    long pcTick=device=="pc"?GetTickCount64():0;
                    long probeStarted=Environment.TickCount64;
                    var result=await Probe(action=="list"?["--list"]:["--device",device,"--token",token]);
                    if(action=="probe" && result["ok"]?.GetValue<bool>()==true) {
                        result["device"]=device; result["token"]=token;
                        result["locks"]=Locks();
                        if(result["guidance"]!=null||result["mode"]?.ToString()=="training")result["ready"]=false;
                        if(result["ready"]?.GetValue<bool>()==true||LessonAvailable(result)) {
                            // Count the entire PC read against the displayed time. Recognition
                            // and a modal confirmation dialog can each take several seconds.
                            var now=Environment.TickCount64;
                            seen=device=="pc"&&result["mode"]?.ToString()=="joint"?probeStarted:now;
                            if(PcClockIssue(result,now-seen) is string issue){
                                result["clockWarning"]=issue;
                            }else{
                                verified=result.DeepClone().AsObject();
                                pcProbeTick=pcTick;
                            }
                        }
                    }
                    return result;
                } finally {probing=false;}
            case "audit":
                if(probing||launching||worker!=null||!Equipped)throw new Exception("请在任务结束后复核。");
                var key=Get("session");
                var folder=Directory.Exists(runs)?Recovery.Sessions(runs).FirstOrDefault(d=>Path.GetFileName(d)==key):null;
                if(folder==null||Read(Path.Combine(folder,"request.json")) is not JsonObject request||
                    request["session"]?.ToString()!=key||request["mode"]?.ToString()!="joint")
                    throw new InvalidOperationException("未找到本机联合记录。");
                probing=true;
                try{
                    var audit=await Probe(["--single",folder],true);
                    if(audit["session"]?.ToString()!=key||audit["mode"]?.ToString()!="joint")
                        throw new InvalidDataException("复核记录与所选对局不符。");
                    return audit;
                }finally{probing=false;}
            case "start":
            case "lesson":
            case "waitJoint":
                if(smoke||probing||launching||worker!=null)throw new Exception("当前无法启动新的接管。");
                launching=true;
                try {
                    if(action=="start")return await Launch(p,Style(Get("style")));
                    if(!Equipped)throw new Exception("请先连接本地引擎。");
                    if(action=="lesson")
                        return StartWorker(p,LessonRequest(p,verified,Environment.TickCount64-seen));
                    return StartWorker(p,BriefingRequest(p));
                }finally{launching=false;}
            case "stop":Stop();return Status();
            case "status":return Status();
            case "history":return History();
            case "candidate":
                var style=Style(Get("style"));
                var list=Candidates();
                var existing=list.FirstOrDefault(x=>x?["id"]?.ToString()==Get("style"));
                if(existing!=null)list.Remove(existing);
                if(p["add"]?.GetValue<bool>()==true) {
                    var item=style.DeepClone().AsObject();
                    item["version"]=pool["version"]!.DeepClone();
                    item["addedAt"]=DateTimeOffset.Now.ToString("O");
                    list.Add(item);
                }
                Save(TrainingPath,list);return list;
            case "source":
                var url=Get("url");
                if(!Regex.IsMatch(url,@"^https://www\.bilibili\.com/video/BV[A-Za-z0-9]{10}/?$")
                    ||!styles.Any(s=>s!["sources"]!.AsArray().Any(link=>link!["url"]!.ToString()==url)))
                    throw new Exception("仅允许打开目录中记录的哔哩哔哩视频。");
                if(!smoke)Process.Start(new ProcessStartInfo(url){UseShellExecute=true});return null;
            case "folder":
                Directory.CreateDirectory(runs);
                if(!smoke)Process.Start(new ProcessStartInfo(runs){UseShellExecute=true});return null;
            default:throw new Exception("未知的客户端操作。");
        }
    }
    async Task<JsonObject> Probe(string[] args,bool audit=false)
    {
        if(!File.Exists(python))throw new Exception("未找到本地 ArkHarness 运行环境。");
        var info=new ProcessStartInfo(python){WorkingDirectory=root, UseShellExecute=false,CreateNoWindow=true,
            RedirectStandardOutput=true,RedirectStandardError=true,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
        foreach(var a in new[]{"-B","-X","utf8",audit?"tools/desktop_joint_audit.py":"tools/desktop_probe.py"}.Concat(args))info.ArgumentList.Add(a);
        using var proc=Process.Start(info)!;
        var output=proc.StandardOutput.ReadToEndAsync();
        var errors=proc.StandardError.ReadToEndAsync();
        using var until=new CancellationTokenSource(TimeSpan.FromSeconds(45));
        try {await proc.WaitForExitAsync(until.Token);}
        catch(OperationCanceledException) {
            if(!proc.HasExited)proc.Kill();
            throw new Exception(audit?"读取历史日志超时。":"检测超时，请检查设备并保持整备界面可见。");
        }
        var line=(await output).Split('\n',StringSplitOptions.RemoveEmptyEntries|StringSplitOptions.TrimEntries).LastOrDefault(v=>v.StartsWith('{'));
        if(line==null)throw new Exception((await errors).Trim().Split('\n').LastOrDefault() is string s && s.Length>0?s:"设备检测没有返回结果。");
        return JsonNode.Parse(line)!.AsObject();
    }
    internal static bool CanCaptureSupply(JsonObject? live)=>
        live!=null&&SupplyHandoff.StandardPreparation(live)&&
        live["ok"] is JsonValue ok&&ok.TryGetValue<bool>(out var valid)&&valid&&
        live["ready"] is JsonValue ready&&ready.TryGetValue<bool>(out var prepared)&&prepared&&
        live["source"]?.ToString()=="adb"&&live["scene"]?.ToString()=="preparation"&&
        (!live.ContainsKey("replay")||live["replay"] is JsonValue replay&&replay.TryGetValue<bool>(out var saved)&&!saved)&&
        live["guidance"]==null&&!live.ContainsKey("unverified");

    bool KnownPreparation(JsonObject? live)=>CanCaptureSupply(live)&&
        pool["bands"] is JsonObject bands&&bands.ContainsKey(live!["commander"]!.GetValue<string>());

    internal bool CanOfferCapture(JsonObject? live)=>Equipped&&!probing&&!launching&&worker==null&&
        Environment.TickCount64-seen is >=0 and <=90000&&KnownPreparation(live)&&JsonNode.DeepEquals(live,verified);

    static bool MatchesCaptureContext(JsonObject p,JsonObject live)=>
        p["captureContext"] is JsonObject {Count:4} context&&
        new[]{"modeId","stageId","commander","round"}.All(key=>JsonNode.DeepEquals(context[key],live[key]));

    async Task<JsonObject> Launch(JsonObject p,JsonObject style)
    {
        if(p["captureAfterSupply"]?.GetValue<bool>()!=true)
            return StartWorker(p,SessionRequest(p,style,verified,Environment.TickCount64-seen));

        // Consent belongs to the preparation screen shown in the dialog. Read
        // again after confirmation, before unlocking or saving a request.
        p=p.DeepClone().AsObject();
        var shown=verified;
        try {
            CheckCaptureRequest(p,style,shown,Environment.TickCount64-seen);
            var current=await Probe(["--device","adb","--token",JointToken]);
            if(verified!=shown||current["device"]!=null&&current["device"]!.ToString()!="adb"||
               current["token"]!=null&&current["token"]!.ToString()!=JointToken)
                throw new InvalidOperationException("整备复核已取消或设备已变化，未启动接管。");
            current["device"]="adb";
            current["token"]=JointToken;
            return StartWorker(p,SessionRequest(p,style,current,Environment.TickCount64-seen));
        } finally { verified=null; }
    }

    void CheckCaptureRequest(JsonObject p,JsonObject style,JsonObject? live,long age)
    {
        if(age is <0 or >90000||!KnownPreparation(live)||!MatchesCaptureContext(p,live!)||
           p["device"]?.ToString()!="adb"||p["token"]?.ToString()!=JointToken||p["mode"]?.ToString()!="joint"||
           p["style"]?.ToString()!=style["id"]?.ToString()||p["confirm"]?.GetValue<bool>()!=true||
           p["replay"]?.GetValue<bool>()==true||p["guidance"]!=null||p.ContainsKey("start"))
            throw new InvalidOperationException("未核实本局标准联合整备页，未启动接管。请重新读取并确认。");
    }
    internal static bool ReverseAvailable(JsonObject? match) =>
        match?["mode"]?.ToString()=="solo" && match["device"]?.ToString() is ("adb" or "pc") &&
        Regex.IsMatch(match["modeId"]?.ToString()??"", @"\Amode_single_(1[0-9]|20)\z") &&
        match["ready"]?.GetValue<bool>()==true && match["round"]?.GetValue<int>() is >=1 and <=15 &&
        match["replay"]?.GetValue<bool>()!=true && match["guidance"]==null &&
        match["source"]?.ToString() is not ("history" or "replay" or "image" or "file");
    internal static string? PcClockIssue(JsonObject match,long age)
    {
        if(match["device"]?.ToString()!="pc"||match["mode"]?.ToString()!="joint")return null;
        if(match.ContainsKey("clockWarning"))
            return match["clockWarning"]?.ToString()=="short"?"short":"unreadable";
        if(age<0||match["clockSeconds"] is not JsonValue raw||!raw.TryGetValue<int>(out var seconds)
           ||seconds is <0 or >215)return "unreadable";
        return age>=(seconds-5)*1000L?"short":null;
    }
    static void RequirePcTime(JsonObject match,long age)
    {
        if(PcClockIssue(match,age) is string issue)
            throw new InvalidOperationException(issue=="short"
                ?"估计整备余时不超过 5 秒，未启动接管。请手动完成本轮，下一轮再读取。"
                :"未读清整备倒计时，未启动接管。请保持右上角无遮挡并重新读取。");
    }
    internal static void BindPcTime(JsonObject req, JsonObject match, long started, long now)
    {
        // GetTickCount64 has the same origin in the desktop and worker processes.
        // Neither the confirmation dialog nor process startup buys more time.
        if(started<=0||now<started||now-started>90000||match["device"]?.ToString()!="pc"||
           match["mode"]?.ToString()!="joint"||!JsonNode.DeepEquals(req["round"],match["round"])||
           match["round"]==null)throw new InvalidOperationException("请重新读取整备画面。");
        RequirePcTime(match,now-started);
        req["pcProbeTick"]=started;
        req["pcProbeSeconds"]=match["clockSeconds"]!.DeepClone();
    }
    internal JsonObject SessionRequest(JsonObject p,JsonObject style, JsonObject? verified, long age)
    {
        if(p["captureAfterSupply"]?.GetValue<bool>()==true)CheckCaptureRequest(p,style,verified,age);
        var device=p["device"]!.GetValue<string>();
        var token=p["token"]!.GetValue<string>();
        string? mode=verified?["mode"]?.ToString();
        if(verified==null||!Equipped||!ValidTarget(device,token)||verified["device"]!.ToString()!=device||
           verified["token"]!.ToString()!=token||mode is not ("solo" or "joint")||p["mode"]?.ToString()!=mode||
           age is <0 or >90000)throw new Exception("请重新读取当前设备的整备画面。");
        RequirePcTime(verified,age);
        if(style["status"]!.ToString()!="rules"||p["confirm"]?.GetValue<bool>()!=true)throw new Exception("该流派未确认接管。");
        if(mode=="joint"&&Strategy.StandardIssue(verified["modeId"]?.ToString(),style["id"]?.ToString()) is {Length:>0} issue)
            throw new InvalidOperationException(issue+"，请切换流派。");
        var req=new JsonObject {["device"]=device,["token"]=token,["style"]=style["id"]!.DeepClone(),["mode"]=mode,
            ["clientVersion"]=Program.Version,["buildId"]=Program.BuildId(Program.FindRoot()),
            ["preferReward"]=mode=="solo"&&p["preferReward"]?.GetValue<bool>()==true,
            ["boardEvidence"]=mode=="joint"&&p["boardEvidence"]?.GetValue<bool>()==true,
            ["ownerPid"]=Environment.ProcessId,["allowPivot"]=mode=="solo"&&p["allowPivot"]?.GetValue<bool>()==true};
        foreach(var key in new[]{"modeId","round","commander","stageId"})if(verified[key]!=null)req[key]=verified[key]!.DeepClone();
        if(p["reverse"]?.GetValue<bool>()==true){
            if(!ReverseAvailable(verified)||p["style"]?.ToString()!=req["style"]!.ToString()||
               p["replay"]?.GetValue<bool>()==true||p["guidance"]!=null||
               req["allowPivot"]!.GetValue<bool>()||req["preferReward"]!.GetValue<bool>())
                throw new InvalidOperationException("自动搭阵与倒转仅支持独立模拟 N10–N20。请关闭免费招募改选和自动转阵。");
            req["reverse"]=true;
        }
        AlphaModel.Bind(p,req);
        BindSquad10(p,req,verified);
        if(p["alliance13"]?.GetValue<bool>()==true){
            if(req["squad10"]!=null||!AllianceAvailable(verified)||!AllianceFiles()||
                p["style"]?.ToString()!=req["style"]!.ToString())
                throw new InvalidOperationException("13 流派试评需要终极模拟整备页、指挥官复奏和完整的模型文件。");
            req["alliance13"]=true;
        }
        return req;
    }
    internal static bool LessonAvailable(JsonObject? data)
    {
        return data?["ok"]?.GetValue<bool>()==true && data["ready"]?.GetValue<bool>()==false &&
            data["source"]?.ToString() is ("adb" or "device") && data["replay"]?.GetValue<bool>()!=true &&
            data["device"]?.ToString()=="adb" && data["token"]?.ToString()==JointToken &&
            data["scene"]?.ToString() is ("trainingHud" or "trainingGuide") &&
            data["mode"]?.ToString()=="training" && data["modeId"]?.ToString()=="mode_training_2" &&
            data["guidance"] is JsonObject guide && guide["entry"]?.ToString() is {Length:>0} entry &&
            entry is not ("trait" or "purchase_bison" or "bench") &&
            (guide["phase"]?.ToString() switch {
                "briefing" or "selection" or "squad" => data["round"]==null&&entry!="deploy",
                "preparation" => data["round"]?.GetValue<int>()==1 &&
                    (entry is ("prep_intro" or "funds" or "preview_bison") ||
                     entry=="deploy" && data["scene"]?.ToString()=="trainingHud" &&
                     guide["guide"]?.ToString()=="deploy" && guide["milestone"]?.ToString()=="deploy_prompt"),
                _ => false
            });
    }
    internal static JsonObject LessonRequest(JsonObject p,JsonObject? verified,long age)
    {
        if(age is <0 or >60000||!LessonAvailable(verified)||verified!["source"]?.ToString()!="adb"||
           p["device"]?.ToString()!="adb"||p["token"]?.ToString()!=JointToken||
           p["mode"]?.ToString()!="training"||p["confirm"]?.GetValue<bool>()!=true||
           p.Any(x=>x.Key is not ("device" or "token" or "mode" or "confirm" or "unlock" or "lessonEvidence")))
            throw new InvalidOperationException("请重新读取 MuMu 0 号机当前的入门协议引导。");
        return new JsonObject {["device"]="adb",["token"]=JointToken,["mode"]="training",["modeId"]="mode_training_2",
            ["start"]="trainingLesson",["entry"]=verified["guidance"]!["entry"]!.DeepClone(),
            ["phase"]=verified["guidance"]!["phase"]!.DeepClone(),["confirmed"]=true,["firstDeployment"]=true,
            ["lessonEvidence"]=p["lessonEvidence"]?.GetValue<bool>()==true,
            ["clientVersion"]=Program.Version,["buildId"]=Program.BuildId(Program.FindRoot()),["ownerPid"]=Environment.ProcessId};
    }
    internal JsonObject BriefingRequest(JsonObject p)
    {
        if(p["reverse"]?.GetValue<bool>()==true)
            throw new InvalidOperationException("联合模拟不能启用电表倒转。");
        if(p["alliance13"]?.GetValue<bool>()==true)
            throw new InvalidOperationException("标准模拟预热不能使用终极模拟试评。");
        if(p["squad10"]?.GetValue<bool>()==true)
            throw new InvalidOperationException("启用 squad-10 请先手选指挥官，再从联合整备页开始任务。");
        if(p["device"]?.ToString()!="adb"||p["token"]?.ToString()!=JointToken||p["mode"]?.ToString()!="joint"||
           p["confirm"]?.GetValue<bool>()!=true||new[]{"modeId","round","commander","stageId"}.Any(k=>p[k]!=null))
            throw new InvalidOperationException("等待联合开局仅支持 MuMu 0 号机的标准模拟，请重新确认。");
        var style=Style(p["style"]?.ToString()??Strategy.JointDefault);
        if(Strategy.StandardIssue("mode_multi_funny",style["id"]?.ToString()) is {Length:>0} issue)
            throw new InvalidOperationException(issue+"，请切换流派。");
        if(!Strategy.StandardChoices(pool,styles).Any(s=>s["id"]!.ToString()==style["id"]!.ToString()))
            throw new InvalidOperationException("请选择已实装的流派。");
        // A future briefing has no verified map, commander or round yet.
        var req=new JsonObject {["device"]="adb",["token"]=JointToken,["mode"]="joint",["start"]="jointBriefing",
            ["style"]=style["id"]!.DeepClone(),["clientVersion"]=Program.Version,["buildId"]=Program.BuildId(Program.FindRoot()),
            ["ownerPid"]=Environment.ProcessId,["allowPivot"]=false,["preferReward"]=false,
            ["boardEvidence"]=p["boardEvidence"]?.GetValue<bool>()==true};
        AlphaModel.Bind(p,req);
        return req;
    }
    JsonObject StartWorker(JsonObject p,JsonObject req)
    {
        pendingCapture=null;
        if(smoke||!Equipped)throw new InvalidOperationException("当前无法启动接管。");
        var alpha=req["alphaModel"]?.GetValue<string>();
        if(alpha!=null)AlphaModel.Verify(root,alpha);
        // Shared by normal, training and prewarmed starts. Do this before
        // consuming an unlock or creating a session, including on UAC paths.
        try {
            Recovery.CheckWorkerAvailable();
            Recovery.BindOwner(req);
        } catch {
            verified=null;
            throw;
        }
        var device=req["device"]!.GetValue<string>();
        if(!Recovery.Reconcile(root)){
            verified=null;
            throw new Exception("无法确认上次任务已退出或恢复停止标记。请检查旧窗口和运行记录，保持停止状态。");
        }
        if(device=="pc"&&req["mode"]?.ToString()=="joint")
            BindPcTime(req,verified??throw new InvalidOperationException("请重新读取整备画面。"),pcProbeTick,GetTickCount64());
        var marker=Marker(device);
        var approved=StopPermit.Approved(marker,p);
        var id=Guid.NewGuid().ToString("N");
        var nextSession=DateTime.Now.ToString("yyyyMMdd-HHmmss-")+id[..6];
        if(Directory.Exists(Path.Combine(runs,nextSession)))
            throw new IOException("本次任务目录已存在，请重新检测后再启动。");
        session=nextSession;
        activeRunId=id;
        requestedAlpha=alpha;
        req["session"]=session;
        req["runId"]=id;
        req["workerExitRequired"]=true;
        var file=Path.Combine(RunDir,"request.json");
        var info=new ProcessStartInfo(python){WorkingDirectory=root,UseShellExecute=device=="pc",
            WindowStyle=ProcessWindowStyle.Hidden,CreateNoWindow=true};
        if(device=="pc")info.Verb="runas";
        foreach(var a in new[]{"-B","-u","-X","utf8",Path.Combine(root,"tools/desktop_worker.py"),"--request",file})info.ArgumentList.Add(a);
        stopping=stopWriteUnconfirmed=exitWriteFailed=false;
        briefing=req["start"]?.ToString()=="jointBriefing";
        verified=null;
        try {
            ArmStopChannel(req);
            Save(file,req);
        } catch {
            CloseStopChannel();
            throw;
        }
        try {
            if(approved!=null) {
                File.Move(marker,Path.Combine(RunDir,"prior-stop"));
                lockFile=marker;
            }
            StopPermit.BeforeLaunch(marker,RunDir,approved);
            worker=Process.Start(info)??throw new Exception("控制进程未启动。");
            var started=worker;
            pendingCapture=SupplyHandoff.Arm(p["captureAfterSupply"]?.GetValue<bool>()==true,
                req,started.Id,approved);
            started.Exited+=(_,_)=>{
                if(window.Dispatcher.HasShutdownStarted)return;
                try {window.Dispatcher.BeginInvoke(()=>{
                    if(worker!=started)return;
                    try {
                        Status();
                        if(window is Shell shell)shell.RefreshWorkerExit();
                    }
                    catch(Exception e) when(e is IOException or UnauthorizedAccessException) {
                        // Keep ownership until the next poll retries the recovery write.
                    }
                });}
                catch(InvalidOperationException) { /* Window already closed. */ }
            };
            started.EnableRaisingEvents=true;
            if(device=="pc")window.WindowState=WindowState.Minimized;
            return Status();
        } catch(Exception ex) {
            if(worker!=null)Stop();
            else {
                CloseStopChannel();
                Restore();
                Save(Path.Combine(RunDir,"status.json"),new JsonObject{["session"]=session,["runId"]=id,["state"]="error",["message"]=ex.Message});
            }
            throw;
        }
    }
    void Restore()
    {
        if(lockFile==null)return;
        Recovery.Restore(RunDir,lockFile);
        lockFile=null;
    }
    public void Stop()
    {
        if(launching)verified=null;
        pendingCapture=null;
        StopSampling();
        StopReview();
        if(worker==null)return;
        // Both transports are per run. A successful send survives retries,
        // but only a final worker report can confirm a stop.
        var sentBefore=stopping&&!stopWriteUnconfirmed;
        stopping=true;
        var signaled=SignalStopChannel();
        stopWriteUnconfirmed=!signaled&&!sentBefore;
        try {
            File.WriteAllText(Path.Combine(RunDir,"STOP"),"");
            stopWriteUnconfirmed=false;
        } catch(Exception e) when(!stopWriteUnconfirmed&&(e is IOException or UnauthorizedAccessException)) {
            // The event or a previous send is still pending. Keep waiting for the receipt.
        }
        finally { Restore(); }
    }
    // Only the owning UI can observe the exit after status.json was published.
    // Keep the observation separate so the worker's final receipt stays intact.
    static bool RecordExit(string dir,string session,int pid,int code,string? runId)
    {
        var file=Path.Combine(dir,"worker-exit.json");
        var data=new JsonObject{["session"]=session,["pid"]=pid,["exitCode"]=code};
        if(runId!=null)data["runId"]=runId;
        try {
            // A leftover witness belongs to an earlier write. Preserve the conflict.
            using(var temp=File.Open(file+".tmp",FileMode.CreateNew,FileAccess.Write,FileShare.None))
                temp.Write(Encoding.UTF8.GetBytes(data.ToJsonString()));
            File.Move(file+".tmp",file);
            return true;
        } catch(Exception ex) when(ex is IOException or UnauthorizedAccessException) {
            return false;
        }
    }
    static void CheckExit(string dir,JsonObject status,bool failed=false,JsonObject? historyRequest=null,
                          string? activeRunId=null)
    {
        status.Remove("exitUnconfirmed");
        if(status["state"]?.ToString() is not ("done" or "stopped"))return;
        try {
            var request=historyRequest??Read(Path.Combine(dir,"request.json")) as JsonObject;
            var text=request?["clientVersion"]?.ToString()??"";
            if(text.StartsWith('v'))text=text[1..];
            bool known=Version.TryParse(text,out var version)&&version.Build>=0&&version.Revision<0;
            bool legacy=historyRequest!=null&&activeRunId==null&&known&&version<new Version(0,8,0);
            bool requireRunId=activeRunId!=null||!known||version>=new Version(0,8,2);
            var flag=request?["workerExitRequired"];
            if(legacy&&flag==null)return;
            var file=Path.Combine(dir,"worker-exit.json");
            if(!legacy&&(flag is not JsonValue required||!required.TryGetValue<bool>(out var enabled)||!enabled||
                         request?["session"]?.ToString()!=Path.GetFileName(dir)||
                         File.Exists(file+".tmp")||Directory.Exists(file+".tmp")))failed=true;
            if(!failed&&Read(file) is JsonObject record&&record.Count==(requireRunId?4:3)&&
               record["session"] is JsonValue sessionId&&
               sessionId.TryGetValue<string>(out var id)&&id==Path.GetFileName(dir)&&
               record["pid"] is JsonValue process&&process.TryGetValue<int>(out var pid)&&pid>0&&
               status["pid"] is JsonValue original&&original.TryGetValue<int>(out var expected)&&pid==expected&&
               record["exitCode"] is JsonValue result&&result.TryGetValue<int>(out int code)&&code==0){
                if(!requireRunId)return;
                if(known&&request?["runId"] is JsonValue field&&field.TryGetValue<string>(out var runId)&&
                   runId!=null&&Regex.IsMatch(runId,@"\A[0-9a-f]{32}\z")&&
                   id.EndsWith("-"+runId[..6],StringComparison.Ordinal)&&
                   (activeRunId==null||activeRunId==runId)&&
                   JsonNode.DeepEquals(status["runId"],field)&&JsonNode.DeepEquals(record["runId"],field))return;
            }
        } catch(Exception e) when(e is ArgumentException or InvalidOperationException or JsonException) {
            // JsonObject can first detect duplicate keys when its property map is accessed.
        }
        status["unverified"]=true;
        status["exitUnconfirmed"]=true;
    }
    JsonObject Status()
    {
        // Check exit first so a final receipt written during polling cannot be replaced.
        var exited=worker?.HasExited==true;
        var status=new JsonObject();
        if(session!=null){
            var path=Path.Combine(RunDir,"status.json");
            var row=Read(path) as JsonObject;
            if(exited&&row==null&&File.Exists(path)){
                // The final atomic replacement may have raced the first read.
                // Never replace an unreadable settlement with an invented interruption.
                row=Read(path) as JsonObject??new JsonObject{
                    ["session"]=session,["state"]="unknown",["unverified"]=true,
                    ["message"]="任务已退出，暂时无法读取结束记录。请打开运行记录核对。"};
            }
            if(row!=null)status=row;
        }
        if(session!=null)status=Recovery.CheckSession(status,session);
        // Delivery is a live UI fact. Never trust or persist it as a worker receipt.
        status.Remove("stopWriteUnconfirmed");
        status.Remove("stopSent");
        if(worker!=null&&exited){
            if(pendingCapture!=null&&(stopping||worker.ExitCode!=2))pendingCapture=null;
            try {
                Restore();
                Recovery.Interrupt(RunDir,status);
            } catch {
                // Retry recovery with the same worker, never its capture permission.
                pendingCapture=null;
                throw;
            }
            var code=worker.ExitCode;
            // Record even a crash. A subsequent read must not override an observed failure.
            exitWriteFailed=!RecordExit(RunDir,session!,worker.Id,code,activeRunId)||code!=0;
            worker.Dispose();worker=null;
            CloseStopChannel();
        }
        if(worker==null&&session!=null)CheckExit(RunDir,status,exitWriteFailed,activeRunId:activeRunId);
        if(activeRunId!=null&&status["state"]!=null&&
           (status["runId"] is not JsonValue witness||!witness.TryGetValue<string>(out var identity)||identity!=activeRunId)){
            pendingCapture=null;
            status["unverified"]=true;
        }
        if(requestedAlpha!=null&&status["state"]!=null&&!AlphaModel.MatchesReport(status,requestedAlpha)){
            // A launch error can precede the first worker report. Never use
            // that error as permission to sample or match.
            pendingCapture=null;
            if(status["state"]?.ToString()!="error"||status.ContainsKey("alphaModel"))status["unverified"]=true;
        }
        status["session"]=session;
        status["active"]=worker!=null;
        status["locks"]=Locks();
        if(worker!=null&&stopping){
            if(stopWriteUnconfirmed){
                status["stopWriteUnconfirmed"]=true;
                status["message"]="停止请求未确认发送，控制进程可能仍在操作。请重试停止，确认退出前勿重复操作。";
            }else{
                status["stopSent"]=true;
                status["message"]="已发送停止请求，等待控制进程确认退出。";
            }
        }else if(worker!=null&&status["message"]==null)
            status["message"]=briefing?"正在预热，请先不要匹配。":"正在校验整备画面和本局信息…";
        return status;
    }
    internal SupplyHandoff? TakeCapture(JsonObject status)
    {
        var ticket=pendingCapture;
        pendingCapture=null;
        return ticket!=null&&ticket.Session==session&&worker==null&&!stopping&&
            ticket.Take(status,DateTimeOffset.UtcNow.ToUnixTimeMilliseconds())?ticket:null;
    }
    JsonArray History()
    {
        var list=new JsonArray();
        if(!Directory.Exists(runs))return list;
        foreach(var dir in Recovery.Sessions(runs).Take(50)){
            if(Read(Path.Combine(dir,"request.json")) is not JsonObject req)continue;
            var record=Read(Path.Combine(dir,"status.json")) as JsonObject??new();
            if(req["session"]?.ToString()!=Path.GetFileName(dir))continue;
            record=Recovery.CheckHistory(record,req,Path.GetFileName(dir));
            if(session!=Path.GetFileName(dir)||worker==null)
                CheckExit(dir,record,session==Path.GetFileName(dir)&&exitWriteFailed,req,
                          session==Path.GetFileName(dir)?activeRunId:null);
            if(req["alphaModel"] is JsonValue modelId&&modelId.TryGetValue<string>(out var requested)&&
               (!AlphaModel.Matches(req,requested)||!AlphaModel.MatchesReport(record,requested))&&
               (record["state"]?.ToString()=="done"||record.ContainsKey("alphaModel")))record["unverified"]=true;
            foreach(var k in new[]{"session","mode","device","clientVersion","buildId","start"})record[k]=req[k]?.DeepClone();
            if(req["squad10"] is JsonValue model&&model.TryGetValue<bool>(out var enabled)&&enabled)
                record["squad10Requested"]=true;
            if(req["alliance13"]?.GetValue<bool>()==true)record["alliance13Requested"]=true;
            if(req["reverse"]?.GetValue<bool>()==true)record["reverseRequested"]=true;
            if(req["start"]?.ToString()=="jointBriefing"&&record["style"]!=null)
                record["requestedStyle"]=req["style"]?.DeepClone();
            else record["style"]=req["style"]?.DeepClone();
            if(dir!= (session==null?"":RunDir)||worker==null) {
                if(record["state"]?.ToString() is not ("stopped" or "done" or "error" or "interrupted")){
                    record["state"]="unknown";record["message"]??="没有收到结束回执";
                }
            }
            list.Add(record);
        }
        return list;
    }
}
