using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Windows;
using System.Windows.Controls;

namespace ArkAuto;

public partial class Shell
{
    string LabFile(string name) => Path.Combine(packageRoot,"client","data","lab",name+".json");
    bool HasLab => File.Exists(LabFile("model")) && Program.HasEngine(packageRoot);

    // Only replay precomputed feature vectors. Never pass a session, controller
    // settings or device address to this process.
    async Task<(int count,int taken,int pairs,string detail)> CheckOfflineModel(bool joint=false,bool protection=false,bool timed=false){
        if(((protection||timed)&&!joint)||(timed&&protection))throw new ArgumentException("请选择一种多人复核。");
        var file=timed?"economy-checks":protection?"guard-checks":joint?"joint-checks":"checks";
        var data=JsonNode.Parse(await File.ReadAllTextAsync(LabFile(file)))!;
        int pairs=0;
        if(joint){
            var digest=Convert.ToHexStringLower(SHA256.HashData(await File.ReadAllBytesAsync(LabFile("model"))));
            pairs=data["pairs"]!.GetValue<int>();
            if(Val(data,"modelSha256")!=digest||data["live"]!.GetValue<bool>()||data["seats"]!.GetValue<int>()!=4||pairs<1)
                throw new InvalidDataException("多人样本和本地模型不匹配。");
        }
        var expected=joint?data["cases"]!.AsArray():data.AsArray();
        if(joint&&(expected.Count>pairs||expected.Select(r=>r!["seed"]!.GetValue<int>()).Distinct().Count()!=expected.Count))
            throw new InvalidDataException("多人样本重复或数量不符。");
        var samples=expected.DeepClone().AsArray();
        foreach(var sample in samples.OfType<JsonObject>())
            foreach(var key in sample.Select(p=>p.Key).ToArray())
                if(protection?key is "score" or "take" or "expected":key is not ("style" or "x"))sample.Remove(key);
        var input=samples.ToJsonString();
        if(expected.Count==0||!new[]{"court","leithanien"}.All(id=>expected.Any(r=>Val(r,"style")==id)))
            throw new InvalidDataException("缺少专项校验样本。");
        var start=new ProcessStartInfo(Path.Combine(packageRoot,".runtime/ark-full/ArkHarness/runtime/python.exe")){
            WorkingDirectory=packageRoot,UseShellExecute=false,CreateNoWindow=true,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardInputEncoding=new UTF8Encoding(false)
        };
        var script=protection?"desktop_joint_trial.py":"desktop_specialist.py";
        foreach(var arg in new[]{"-I","-B","-X","utf8",Path.Combine(packageRoot,"tools",script),LabFile("model")})
            start.ArgumentList.Add(arg);
        using var process=Process.Start(start)??throw new IOException("无法启动离线校验。");
        using var limit=new CancellationTokenSource(TimeSpan.FromSeconds(20));
        var output=process.StandardOutput.ReadToEndAsync();
        var errors=process.StandardError.ReadToEndAsync();
        try{
            await process.StandardInput.WriteAsync(input.AsMemory(),limit.Token);
            process.StandardInput.Close();
            await process.WaitForExitAsync(limit.Token);
            await errors;
            if(process.ExitCode!=0)throw new InvalidDataException("候选模型或样本格式不正确。");
            var actual=JsonNode.Parse(await output)!.AsArray();
            if(actual.Count!=expected.Count)throw new InvalidDataException("评分数量不符。");
            for(int i=0;i<expected.Count;i++){
                double error=Math.Abs(actual[i]!["score"]!.GetValue<double>()-expected[i]!["score"]!.GetValue<double>());
                if(!double.IsFinite(error)||error>=1e-8||actual[i]!["take"]!.GetValue<bool>()!=expected[i]!["take"]!.GetValue<bool>())
                    throw new InvalidDataException("专项模型评分与验收记录不一致。");
                if(protection&&(actual[i]!["checks"] is not JsonArray checks||
                   !JsonNode.DeepEquals(checks,expected[i]!["expected"])))
                    throw new InvalidDataException("保护规则的复算结果有变化。");
            }
            var detail=joint?string.Join("\n",Enumerable.Range(0,actual.Count)
                .GroupBy(i=>(mode:Val(expected[i],"mode"),style:Val(expected[i],"style")))
                .OrderBy(group=>group.Key.mode).Select(group=>{
                    var mode=Strategy.ModeName(new(){["modeId"]=group.Key.mode});
                    var style=Val(styles.First(s=>Val(s,"id")==group.Key.style),"name");
                    var adopted=group.Count(i=>actual[i]!["take"]!.GetValue<bool>());
                    if(protection){
                        var checks=group.SelectMany(i=>actual[i]!["checks"]!.AsArray().OfType<JsonObject>()).ToArray();
                        var denied=checks.Count(c=>!Flag(c,"allow"));
                        return $"{mode} · {style}　核对 {checks.Length} 项提案，拦下 {denied} 项";
                    }
                    return $"{mode} · {style}　评分 {group.Count()} 次，采纳 {adopted} 次";
                })):"";
            if(timed){
                var groups=data["groups"]!.AsArray().OfType<JsonObject>().ToArray();
                string[] batches=["replay","fresh","held","new"];
                if(groups.Length!=batches.Length||groups.Sum(g=>g["pairs"]!.GetValue<int>())!=pairs||
                   expected.Any(c=>!batches.Contains(Val(c,"batch"))))throw new InvalidDataException("限时样本分组不符。");
                detail=string.Join("\n",batches.Select(batch=>{
                    var g=groups.Single(r=>Val(r,"batch")==batch);
                    var indices=Enumerable.Range(0,expected.Count).Where(i=>Val(expected[i],"batch")==batch).ToArray();
                    int taken=indices.Count(i=>Flag(actual[i],"take")),changed=g["changed"]!.GetValue<int>();
                    int rounds=g["rounds"]!.GetValue<int>(),shortfalls=g["shortfalls"]!.GetValue<int>();
                    int unready=g["unready"]!.GetValue<int>();
                    int dice=g["dice"]!.GetValue<int>(),confirmed=g["confirmed"]!.GetValue<int>();
                    if(changed<0||changed>taken||shortfalls<0||shortfalls>rounds||unready<0||unready>rounds||
                       rounds<60||dice<0||confirmed<0||confirmed>rounds-unready||
                       g["pairs"]!.GetValue<int>()!=60||indices.Length>60)
                        throw new InvalidDataException("限时样本计数不符。");
                    var name=batch switch {"fresh"=>"复测组","held"=>"校验组","new"=>"新开局",_=>"调参组"};
                    return $"{name}　改选 {changed} 局，满手保护 {g["fullHand"]} 次，避开骰子 {dice} 次，预留不足 {shortfalls}/{rounds}，未就绪或未确认 {rounds-confirmed}";
                }));
            }
            return (actual.Count,actual.Count(it=>it!["take"]!.GetValue<bool>()),pairs,detail);
        }finally{if(!process.HasExited)process.Kill();}
    }
    void AddModelCheck(StackPanel panel){
        if(!HasLab)return;
        if(coverage.TryGetValue("court",out var court)&&coverage.TryGetValue("leithanien",out var leith)&&
           court.BatchPass is bool passed&&court.Batch==leith.Batch&&court.Phase==leith.Phase&&passed==leith.BatchPass){
            var split=court.Phase=="test"?"独立测试集":"验证集";
            var verdict=passed?"离线筛选通过":"离线筛选未通过";
            var commands=court.Commands==leith.Commands?court.Commands:null;
            var trace=court.Trace==leith.Trace?court.Trace:null;
            bool eligible=passed&&commands?.Complete==true&&trace?.Complete==true;
            var stage=control.Squad10Ready&&court.Batch=="squad-10"?"本页仅离线复算，实机试用请在联合接管时勾选":
                eligible?"尚未部署到多人实机":"暂不具备实机试用条件";
            var counts=trace!=null&&commands!=null?
                $"首次分歧 {commands.Decoded} 条，整局专项提案 {trace.Decoded} 条，阻断 {commands.Blocked+trace.Blocked} 条":
                commands==null?"首条分歧命令未复核":
                $"首条分歧命令可解码 {commands.Decoded} 条，阻断 {commands.Blocked} 条";
            panel.Children.Add(Label($"{court.Batch} {split} · 四合院与莱塔尼亚　{verdict}",12,false,
                passed?"Success":"Warning",5));
            panel.Children.Add(Label($"{counts} · {stage}",12,false,eligible?"Success":"Muted",1));
        }
        void AddCheck(bool joint,bool protection=false,bool timed=false){
            var line=new DockPanel{Margin=new Thickness(0,6,14,0)};
            var button=new Button{Content=timed?"复算限时决策":protection?"复核多人保护":joint?"复算多人样本":"校验候选模型",Height=32,Margin=new Thickness(0,0,12,0)};
            var result=Label(timed?"用本地模型复算限时四人模拟中的分歧，耗时为估算值。":protection?"用另一组离线开局核对换人和就绪时间，计时为估算值。":
                joint?"复算本地四人模拟中的选择，不连接游戏。":"核对四合院和莱塔尼亚的单人离线评分。",12,false,"Muted",6);
            button.Click+=async (_,_)=>{
                button.IsEnabled=false;
                result.Text="正在复算…";
                try{
                    var (count,taken,pairs,detail)=await CheckOfflineModel(joint,protection,timed);
                    result.Text=timed?$"复算 {count} 次，{taken} 次超过阈值。每组 60 局，使用离线回执与通用计时，不含 PC 卖卡预留。\n{detail}":
                        protection?$"另测 {pairs} 组离线开局，评分 {count} 次，{taken} 局进入保护检查。计时为估算值。\n{detail}":
                        joint?$"离线 {pairs} 组开局，共评分 {count} 次，采纳 {taken} 次。未接管游戏。\n{detail}":
                        $"{count} 条评分与验收记录一致。实机模型保持不变。";
                }
                catch(Exception){result.Text="校验失败，请检查本地模型和样本文件。";}
                finally{button.IsEnabled=true;}
            };
            line.Children.Add(button);line.Children.Add(result);panel.Children.Add(line);
        }
        AddCheck(false);
        if(File.Exists(LabFile("joint-checks")))AddCheck(true);
        if(File.Exists(LabFile("guard-checks")))AddCheck(true,true);
        if(File.Exists(LabFile("economy-checks")))AddCheck(true,timed:true);
    }
}
