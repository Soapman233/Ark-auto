namespace ArkAuto;

internal static partial class Recovery
{
    static void CheckStopPermit(string root)
    {
        static void Denied(Action action)
        {
            try { action(); }
            catch(InvalidOperationException) { return; }
            throw new Exception("停止标记变更后仍允许启动");
        }

        foreach(var device in new[]{"pc","adb"}) {
            var area=Directory.CreateDirectory(Path.Combine(root,"permits",device)).FullName;
            Directory.CreateDirectory(Path.Combine(area,".runtime"));
            var marker=Marker(area,device);
            var saved=Path.Combine(area,"prior-stop");
            var absent=new JsonObject {["unlock"]=false,["stopVersion"]=""};
            StopPermit.BeforeLaunch(marker,area,StopPermit.Approved(marker,absent));
            File.WriteAllText(marker,"");
            Denied(()=>StopPermit.Approved(marker,absent));
            var displayed=StopPermit.Snapshot(kind=>Marker(area,kind));
            var unlock=new JsonObject {["unlock"]=true,["stopVersion"]=displayed[device+"Version"]!.GetValue<string>()};
            var authorized=StopPermit.Approved(marker,unlock);
            File.Move(marker,saved);
            StopPermit.BeforeLaunch(marker,area,authorized);
            Restore(area,marker);
            // The second file also has empty contents. A Boolean flag or
            // a content-only digest would accept this replacement.
            File.Move(marker,Path.Combine(area,"old"));
            Denied(()=>StopPermit.Approved(marker,unlock));
            File.WriteAllText(marker,"");
            Denied(()=>StopPermit.Approved(marker,unlock));
            File.Move(marker,saved);
            Denied(()=>StopPermit.BeforeLaunch(marker,area,authorized));
            Restore(area,marker);
            var replacement=StopIdentity.Read(marker);
            if(replacement==null||replacement==authorized)throw new Exception("未恢复新的停止标记");
            File.Move(marker,saved);
            File.WriteAllText(marker,"newer");
            Denied(()=>StopPermit.BeforeLaunch(marker,area,replacement));
            Restore(area,marker);
            if(File.ReadAllText(marker)!="newer")throw new Exception("新停止标记被覆盖");
        }
    }

    // All files are synthetic. Process identity is tested only on this UI.
    public static void SelfTest()
    {
        var root=Directory.CreateTempSubdirectory("ArkAuto-Recovery-").FullName;
        try {
            static void Check(bool ok,string what){if(!ok)throw new Exception("恢复验收失败　"+what);}
            static bool Gone(int pid,DateTime stamp)=>false;
            CheckWorkerAvailable(root,[]);
            CheckStopPermit(root);
            var shared=Path.Combine(root,"ArkAuto","worker.lock");
            using(var other=File.Open(shared,FileMode.Open,FileAccess.ReadWrite,FileShare.None)){
                bool rejected=false;
                try{CheckWorkerAvailable(root,[]);}catch(InvalidOperationException ex){rejected=ex.Message.Contains("另一任务");}
                Check(rejected,"跨版本任务尚未退出");
            }
            CheckWorkerAvailable(root,[]);
            foreach(var old in new[]{"source-root","portable-copy"}){
                var previous=Path.Combine(root,old);
                var image=Path.Combine(previous,@".runtime\ark-full\ArkHarness\runtime\python.exe");
                var locks=Directory.CreateDirectory(Path.Combine(previous,"runs/desktop"));
                using(var held=File.Create(Path.Combine(locks.FullName,"worker.lock"))){
                    CheckWorkerAvailable(root,[Path.Combine(previous,"other","python.exe")]);
                    bool rejected=false;
                    try{CheckWorkerAvailable(root,[image]);}catch(InvalidOperationException ex){rejected=ex.Message.Contains("另一任务");}
                    Check(rejected,"旧目录任务互斥 "+old);
                }
                CheckWorkerAvailable(root,[image]);
            }
            using(var owner=System.Diagnostics.Process.GetCurrentProcess()){
                var request=new JsonObject();
                BindOwner(request);
                var savedRequest=JsonNode.Parse(request.ToJsonString())!;
                Check(savedRequest["ownerPid"]!.GetValue<int>()==owner.Id&&
                      savedRequest["ownerCreatedUtcFileTime"]!.GetValue<long>()==owner.StartTime.ToUniversalTime().ToFileTimeUtc(),
                      "原桌面窗口进程和启动时间");
            }
            Directory.CreateDirectory(Path.Combine(root,".runtime"));
            var runs=Path.Combine(root,"runs/desktop");
            const string session="20260101-010000-test";
            var matching=new JsonObject{["session"]=session,["state"]="done"};
            Check(ReferenceEquals(CheckSession(matching,session),matching),"保留同任务回执");
            var requestInfo=new JsonObject{["device"]="adb",["mode"]="joint",["clientVersion"]="0.6.1",["buildId"]="test"};
            var receipt=requestInfo.DeepClone().AsObject();
            receipt["session"]=session;receipt["state"]="done";receipt["outcome"]="completed";
            Check(ReferenceEquals(CheckHistory(receipt,requestInfo,session),receipt),"保留来源一致的结算");
            const string failedSession="20261229-123456-abcdef";
            var start=requestInfo.DeepClone().AsObject();
            start["runId"]="abcdef1234567890abcdef1234567890";start["modeId"]="mode_multi_abyss";
            var interrupted=start.DeepClone().AsObject();
            interrupted["state"]="error";interrupted["session"]=failedSession;
            interrupted["readyInterruption"]=new JsonObject{["mode"]="mode_multi_abyss",["input"]="sent"};
            Check(ReferenceEquals(CheckHistory(interrupted,start,failedSession),interrupted),"同任务就绪中断");
            foreach(var key in new[]{"runId","missing","modeId","device","prefix"}){
                var req=start.DeepClone().AsObject();
                var row=interrupted.DeepClone().AsObject();
                if(key=="runId")row[key]="abcdef1234567890abcdef1234567891";
                if(key=="missing")row.Remove("runId");
                if(key=="device")row.Remove("device");
                if(key=="modeId")req[key]="mode_multi_funny";
                if(key=="prefix"){req["runId"]=new string('b',32);row["runId"]=req["runId"]!.DeepClone();}
                var checkedRow=CheckHistory(row,req,failedSession);
                Check(checkedRow["unverified"]?.GetValue<bool>()==true&&checkedRow["readyInterruption"]==null,
                      "就绪提示来源不明 "+key);
            }
            foreach(var key in new[]{"device","mode","clientVersion","buildId"}){
                var conflict=receipt.DeepClone().AsObject();
                conflict[key]="other";
                Check(CheckHistory(conflict,requestInfo,session)["unverified"]?.GetValue<bool>()==true,"历史来源冲突 "+key);
                conflict.Remove(key);
                Check(CheckHistory(conflict,requestInfo,session)["outcome"]==null,"历史来源缺失 "+key);
            }
            foreach(var wrong in new JsonNode?[]{null,JsonValue.Create("other"),JsonValue.Create(12)}){
                var stale=new JsonObject{["session"]=wrong,["state"]="done",["outcome"]="completed"};
                var flagged=CheckSession(stale,session);
                Check(flagged["unverified"]?.GetValue<bool>()==true&&flagged["outcome"]==null&&
                    flagged["state"]?.ToString()=="unknown"&&stale["state"]?.ToString()=="done","拒绝串局回执");
            }
            var dir=Directory.CreateDirectory(Path.Combine(runs,session)).FullName;
            var saved=Path.Combine(dir,"prior-stop");
            var file=Path.Combine(dir,"status.json");
            var last=Path.Combine(dir,"last-observation.json");
            var lockFile=Path.Combine(runs,"worker.lock");
            const string snapshot="""{"session":"20260101-010000-test","pid":202,"state":"running","actions":6,"round":1,"updatedAt":"observed"}""";
            File.WriteAllText(Path.Combine(dir,"request.json"),"""{"session":"20260101-010000-test","device":"adb","ownerPid":101}""");
            File.WriteAllText(file,snapshot);
            File.WriteAllText(saved,"original");
            File.WriteAllText(Marker(root,"pc"),"independent");
            using(var busy=File.Create(lockFile))Check(!Reconcile(root,Gone),"控制任务未退出");
            foreach(int live in new[]{101,202})Check(!Reconcile(root,(id,_)=>id==live),"活动进程");
            Check(File.Exists(saved)&&File.ReadAllText(file)==snapshot&&!File.Exists(last),"保留现场");
            Check(Reconcile(root,Gone)&&File.ReadAllText(last)==snapshot,"原始回执");
            var result=File.ReadAllText(file);
            var state=JsonNode.Parse(result)!;
            Check(state["state"]!.ToString()=="interrupted"&&state["updatedAt"]!.ToString()=="observed"&&
                  state["actions"]!.GetValue<int>()==6&&state["outcome"]==null,"未推断战果");
            Check(File.ReadAllText(Marker(root,"adb"))=="original"&&File.ReadAllText(Marker(root,"pc"))=="independent","独立停止标记");
            Check(Reconcile(root,Gone)&&File.ReadAllText(file)==result,"可重复启动");
            const string done="""{"state":"done","outcome":"completed"}""";
            File.WriteAllText(file,done);
            File.WriteAllText(saved,"earlier");
            Check(Reconcile(root,Gone)&&File.ReadAllText(file)==done&&File.ReadAllText(Marker(root,"adb"))=="original"&&
                  !File.Exists(saved),"保留结算与新停止请求");
            File.Move(Marker(root,"adb"),saved);
            File.Delete(file);
            Check(Reconcile(root,Gone)&&File.ReadAllText(Marker(root,"adb"))=="original"&&
                  JsonNode.Parse(File.ReadAllText(file))!["state"]!.ToString()=="interrupted","启动前意外退出");
        } finally {
            if(Path.GetDirectoryName(root)==Path.TrimEndingDirectorySeparator(Path.GetTempPath())&&
               Path.GetFileName(root).StartsWith("ArkAuto-Recovery-"))Directory.Delete(root,true);
        }
    }
}
