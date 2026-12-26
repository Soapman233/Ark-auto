namespace ArkAuto;

internal static partial class Recovery
{
    // All fixtures are synthetic, with no access to a real process, marker or game directory.
    public static void SelfTest()
    {
        var root=Directory.CreateTempSubdirectory("ArkAuto-Recovery-").FullName;
        try {
            static void Check(bool ok,string what){if(!ok)throw new Exception("恢复验收失败　"+what);}
            static bool Gone(int pid,DateTime stamp)=>false;
            Directory.CreateDirectory(Path.Combine(root,".runtime"));
            var runs=Path.Combine(root,"runs/desktop");
            const string session="20260101-010000-test";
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
