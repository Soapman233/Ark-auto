#requires -Version 7.5
using namespace Microsoft.CodeAnalysis
using namespace Microsoft.CodeAnalysis.CSharp
using namespace Microsoft.CodeAnalysis.CSharp.Syntax
using namespace System.Collections.Generic

# Compile only the data class and list callbacks. No WPF, process or image decoder.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$file = Join-Path $PSScriptRoot '../client/shell/SupplyReview.cs'
$tree = [CSharpSyntaxTree]::ParseText([IO.File]::ReadAllText($file))
$classes = @($tree.GetRoot().DescendantNodes() | Where-Object {
    $_ -is [ClassDeclarationSyntax] -and $_.Identifier.ValueText -ceq 'SupplyReviewData'
})
if ($classes.Count -ne 1) { throw 'Expected one SupplyReviewData declaration.' }
function Get-ReviewShellMethod([string]$FileName,[string]$Method) {
    $path = Join-Path $PSScriptRoot "../client/shell/$FileName.cs"
    $root = [CSharpSyntaxTree]::ParseText([IO.File]::ReadAllText($path)).GetRoot()
    $methods = @($root.DescendantNodes() | Where-Object {
        $_ -is [MethodDeclarationSyntax] -and $_.Identifier.ValueText -ceq $Method -and
        $_.Parent -is [ClassDeclarationSyntax] -and $_.Parent.Identifier.ValueText -ceq 'Shell'
    })
    if ($methods.Count -ne 1) { throw "Expected one Shell.$Method in $FileName." }
    $methods[0].ToString()
}
$callbacks = @(
    Get-ReviewShellMethod 'SupplyReview' 'AddSupplyReview'
    Get-ReviewShellMethod 'SupplySamples' 'AddSampleButton'
    Get-ReviewShellMethod 'Shell.xaml' 'Val'
) -join [Environment]::NewLine
$fixture = @'
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Text.Json.Nodes;
using System.Security.Cryptography;
using System.Threading.Tasks;

// INSERT_DATA_CLASS

// Only the list boundary is simulated. Hold its second metadata request until
// after the sample callback, so a queued click can be delivered mid-refresh.
sealed class ReviewListProbe
{
    enum Visibility { Visible,Collapsed }
    enum MessageBoxButton { OK,YesNo }
    enum MessageBoxImage { Warning,Question }
    enum MessageBoxResult { Yes,No }
    record Thickness(int A,int B,int C,int D);
    static class MessageBox {
        internal static MessageBoxResult Show(ReviewListProbe ui,string text,string title,params object[] args)
            => MessageBoxResult.Yes;
    }
    class Button {
        public object? Content,Margin,ToolTip;
        public Visibility Visibility;
        public bool IsEnabled=true;
        public event Action<object,object>? Click;
        public void Deliver()=>Click?.Invoke(this,this);
    }
    class WrapPanel {
        public object? Margin;
        public bool IsLoaded=true;
        public List<object> Children=new();
        public event Action<object,object>? Loaded;
        public void Load()=>Loaded?.Invoke(this,this);
    }
    Button Btn(string name,Action callback){
        var b=new Button{Content=name};b.Click+=(_,_)=>callback();return b;
    }
    bool preview,busy,running,closing,Replay,Equipped=true;
    string Device="adb",port="16384",target="";
    object? live;
    Task<JsonObject>? listingSupply;
    ReviewListProbe control=>this;
    readonly TaskCompletionSource<JsonObject> pending=new();
    JsonObject initial=new(),capture=new();
    SupplyReviewData.Session[]? opened;
    readonly List<string> warnings=new();
    int lists,unexpected;
    void Buttons(){}
    void LampState(string text){}
    void Log(string text,string tone=""){if(tone=="warn")warnings.Add(text);}
    void Problem(Exception error)=>unexpected++;
    void StopSampling()=>unexpected++;
    string? ChooseSupplyImport(){unexpected++;return null;}
    Task<JsonObject> SampleSupply(Action<int,int> progress)=>Task.FromResult(capture);
    Task<JsonObject> ReviewSupply(string? id=null,string? file=null,string? sha=null,
                                  string? importPath=null,string? allFramesManifest=null){
        if(id!=null||file!=null||sha!=null||importPath!=null||allFramesManifest!=null)unexpected++;
        return ++lists==1?Task.FromResult(initial):pending.Task;
    }
    void OpenSupplyReview(SupplyReviewData.Session[] sessions)=>opened=sessions;
    // INSERT_LIST_CALLBACKS

    internal void Run(string test,JsonObject packet,JsonObject item,Action<bool,string> check){
        void Expect(bool ok,string label)=>check(ok,test+" "+label);
        string id=item["id"]!.ToString(),old=id[..8]+new string('d',24);
        var next=item.DeepClone().AsObject();
        next["reads"]=3;next["saved"]=2;next["elapsedMs"]=1500;
        next["partial"]=test=="partial";
        var prior=next.DeepClone().AsObject();prior["id"]=old;
        initial=packet.DeepClone().AsObject();
        initial["samples"]=new JsonArray(prior);
        capture=new JsonObject{["folder"]=id,["reads"]=3,["saved"]=2,["elapsedMs"]=1500,
                               ["recorded"]=test=="partial"?2:3};
        var host=new WrapPanel();
        AddSampleButton(host);
        var row=(WrapPanel)host.Children.Single();row.Load();
        var sample=(Button)row.Children[0];
        var entry=(Button)row.Children[2];
        Expect(entry.Visibility==Visibility.Visible&&entry.IsEnabled&&opened==null,"old list available");
        sample.Deliver();
        Expect(lists==2&&listingSupply!=null&&!entry.IsEnabled&&!sample.IsEnabled,"refresh in progress");
        entry.Deliver();
        Expect(opened==null,"queued click cannot open the old list");
        if(test=="cancel")pending.SetCanceled();
        else if(test=="failure")pending.SetException(new IOException());
        else {
            if(test=="saved")next["saved"]=1;
            if(test=="reads")next["reads"]=4;
            if(test=="elapsed")next["elapsedMs"]=1501;
            if(test=="tail")next["partial"]=true;
            if(test=="invalid")next["valid"]=false;
            var data=initial.DeepClone().AsObject();
            if(test!="missing")data["samples"]!.AsArray().Add(next);
            pending.SetResult(data);
        }
        Expect(listingSupply==null&&sample.IsEnabled&&opened==null&&unexpected==0,"no implicit review or preview");
        entry.Deliver();
        if(test is "cancel" or "failure"){
            Expect(entry.Visibility==Visibility.Collapsed&&opened==null&&warnings.Count>0,"no stale fallback");
            return;
        }
        bool matched=test is "complete" or "partial";
        var marked=opened!.Where(s=>s.Title.StartsWith("本次采样",StringComparison.Ordinal)).ToArray();
        Expect(opened![0].Id==old&&opened.Length==(test=="missing"?1:2),"order unchanged");
        Expect(matched?marked.Length==1&&marked[0].Id==id:marked.Length==0&&warnings.Count>0,"exact capture only");
        if(test=="complete"){
            opened=null;
            capture=new JsonObject{["reads"]=0,["recorded"]=0,["saved"]=0};
            sample.Deliver();
            Expect(opened==null&&lists==2&&unexpected==0,"empty follow-up does not fetch or open");
            entry.Deliver();
            Expect(opened is {Length:2}&&opened.All(s=>!s.Title.Contains("本次采样")),"old capture no longer current");
        }
    }
}

public static class ReviewTests
{
    public static int Run()
    {
        int checks=0;
        void Check(bool ok,string name) {
            if(!ok)throw new Exception("Failed: "+name);
            checks++;
        }
        void Reject(string name,Action action) {
            try { action(); } catch(InvalidDataException) { checks++; return; }
            throw new Exception("Unexpected acceptance: "+name);
        }
        // A synthetic black 640 x 360 RGB PNG, with its long zero run compressed here.
        var png="iVBORw0KGgoAAAANSUhEUgAAAoAAAAFoCAIAAABIUN0GAAACtUlEQVR4nO3BMQEAAADCoPVPbQwfo"
                +new string('A',894)+"+Bo3+AAF/RMkcAAAAAElFTkSuQmCC";
        var bytes=Convert.FromBase64String(png);
        var sha=Convert.ToHexStringLower(SHA256.HashData(bytes));
        string id=new('a',32),manifest=new('b',64),other=new('c',64);
        JsonObject Packet()=>new(){["ok"]=true,["ready"]=false,["verifiedLive"]=false,["deviceInputs"]=0};
        var sample=new JsonObject{["id"]=id,["manifestSha"]=manifest,["valid"]=true,["created"]="2026-01-01",
            ["reads"]=1,["saved"]=1,["elapsedMs"]=500,["partial"]=false};
        foreach(var test in new[]{"complete","partial","cancel","failure","missing","invalid","reads","saved","elapsed","tail"})
            new ReviewListProbe().Run(test,Packet(),sample,Check);
        var list=Packet();
        Check(!SupplyReviewData.PendingImports(list),"legacy list has no temporary import warning");
        list["pendingImports"]=false;
        Check(!SupplyReviewData.PendingImports(list),"no pending imports");
        list["pendingImports"]="true";
        Check(!SupplyReviewData.PendingImports(list),"wrong warning type");
        list["pendingImports"]=true;
        Check(SupplyReviewData.PendingImports(list),"pending imports warning");
        list["samples"]=new JsonArray(sample);
        var session=SupplyReviewData.Sessions(list).Single();
        Check(session.Valid&&session.Id==id&&session.Manifest==manifest,"selected manifest");
        var frame=new JsonObject{["index"]=1,["readMs"]=20,["file"]="frame-000.png",["sha256"]=sha,
            ["phase"]="peer",["label"]="队友决策中",["seconds"]=30,["taken"]=new JsonArray(1,4,6)};
        var report=Packet();
        foreach(var key in new[]{"id","manifestSha","reads","saved","elapsedMs","partial"})
            report[key]=sample[key]!.DeepClone();
        report["reviewed"]=1;
        report["frames"]=new JsonArray(frame);
        var selected=SupplyReviewData.Parse(report,session).Frames.Single();
        Check(selected.Sha==sha&&selected.Slots.Contains("1、4、6"),"reviewed slots");
        var image=Packet();
        image["id"]=id;image["file"]=selected.File;image["sha256"]=selected.Sha;
        image["manifestSha"]=manifest;
        image["png"]=png;
        Check(SupplyReviewData.VerifiedPng(image,selected,session).SequenceEqual(bytes),"preview bytes");
        foreach(var key in new[]{"id","file","sha256"}){
            var bad=image.DeepClone().AsObject();
            bad[key]=key switch {"id"=>other[..32],"file"=>"frame-001.png",_=>other};
            Reject("wrong preview "+key,()=>SupplyReviewData.VerifiedPng(bad,selected,session));
            bad.Remove(key);
            Reject("missing preview "+key,()=>SupplyReviewData.VerifiedPng(bad,selected,session));
        }
        Reject("isolated image",()=>SupplyReviewData.VerifiedPng(image,selected with{Bound=false},session));

        void TestFlags(string name,JsonObject packet,Action<JsonObject> read) {
            foreach(var key in new[]{"ok","ready","verifiedLive","deviceInputs"}) {
                var bad=packet.DeepClone().AsObject();
                if(key=="deviceInputs")bad[key]=1;else bad[key]=key!="ok";
                Reject(name+" "+key,()=>read(bad));
                bad.Remove(key);
                Reject(name+" missing "+key,()=>read(bad));
            }
        }
        TestFlags("list",list,x=>SupplyReviewData.Sessions(x));
        TestFlags("report",report,x=>SupplyReviewData.Parse(x,session));
        TestFlags("image",image,x=>SupplyReviewData.VerifiedPng(x,selected,session));
        var empty=Packet();
        empty["samples"]=new JsonArray();
        Check(SupplyReviewData.Sessions(empty).Length==0,"empty history before import");
        string tail=@"supply-samples\"+id+@"\sample.json";
        string path=@"D:\旧版 0.6.3 & 备份\"+tail;
        Check(SupplyReviewData.ImportId(path)==id,"local path preserves the selected session");
        Check(SupplyReviewData.ImportId(path.Replace('\\','/'))==id,"slash path");
        foreach(var prefix in new[]{"", @"..\", @"\", @"D:", @"\\server\share\", "//server/share/",
                    @"\\?\D:\", @"\\.\D:\", "file:///D:/", @"D:\..\a\", @"D:\a.\", @"D:\a \",
                    @"D:\a:b\", "D:\\a\nb\\", @"D:\a\\", "9:\\"})
            Reject("nonlocal or ambiguous prefix "+prefix,()=>SupplyReviewData.ImportId(prefix+tail));
        foreach(var wrong in new[]{path+" ",path+".lnk",path+":stream",path.Replace(id,id.ToUpperInvariant()),
                    path.Replace(id,id[1..]),path.Replace("supply-samples","other"),path.Replace("sample.json","frames.jsonl")})
            Reject("wrong manifest "+wrong,()=>SupplyReviewData.ImportId(wrong));
        foreach(var type in new[]{DriveType.Unknown,DriveType.NoRootDirectory,DriveType.Network,DriveType.CDRom})
            Reject("disallowed drive "+type,()=>SupplyReviewData.RequireLocalDrive(type));
        foreach(var type in new[]{DriveType.Fixed,DriveType.Removable,DriveType.Ram})
            SupplyReviewData.RequireLocalDrive(type);
        var receipt=Packet();
        foreach(var key in new[]{"id","manifestSha","reads","saved","elapsedMs","partial"})
            receipt[key]=sample[key]!.DeepClone();
        receipt["imported"]=true;
        TestFlags("import",receipt,x=>SupplyReviewData.ImportResult(x,id));
        var added=SupplyReviewData.ImportResult(receipt,id);
        Check(added.Imported&&added.Item.Id==id&&added.Item.Manifest==manifest,"import receipt");
        Check(SupplyReviewData.AfterImport([session],added.Item,true).Single()==session,"match refreshed data");
        Reject("wrong session selected",()=>SupplyReviewData.ImportResult(receipt,other[..32]));
        foreach(var key in new[]{"id","manifestSha","reads","saved","elapsedMs","partial","imported"}){
            var bad=receipt.DeepClone().AsObject();
            bad.Remove(key);
            Reject("missing "+key,()=>SupplyReviewData.ImportResult(bad,id));
        }
        void BadImport(string key,JsonNode value){
            var bad=receipt.DeepClone().AsObject();
            bad[key]=value;
            Reject("invalid "+key,()=>SupplyReviewData.ImportResult(bad,id));
        }
        BadImport("imported","true");BadImport("id",id.ToUpperInvariant());
        BadImport("manifestSha",manifest.ToUpperInvariant());BadImport("reads",91);
        BadImport("saved",2);BadImport("saved",0);BadImport("elapsedMs",60001);BadImport("partial",true);
        receipt["imported"]=false;
        Check(!SupplyReviewData.ImportResult(receipt,id).Imported,"exact duplicate");
        receipt["partial"]=true;receipt["reads"]=2;
        Check(SupplyReviewData.ImportResult(receipt,id).Item.Partial,"legacy partial receipt");
        Reject("missing after import",()=>SupplyReviewData.AfterImport([],added.Item,true));
        Reject("missing after duplicate",()=>SupplyReviewData.AfterImport([],added.Item,false));
        foreach(var changed in new[]{session with{Valid=false},session with{Manifest=other},session with{Reads=2},
                    session with{ElapsedMs=501},session with{Saved=2},session with{Partial=true}})
            Reject("changed after import",()=>SupplyReviewData.AfterImport([changed],added.Item,true));
        var full=Enumerable.Range(1,50).Select(n=>session with{Id=n.ToString("x32")}).ToArray();
        Reject("missing new import on full page",()=>SupplyReviewData.AfterImport(full,added.Item,true));
        Check(SupplyReviewData.AfterImport(full,added.Item,false).First()==added.Item,"old duplicate beyond 50");
        var invalidList=list.DeepClone().AsObject();
        invalidList["samples"]![0]!.AsObject().Remove("manifestSha");
        Check(!SupplyReviewData.Sessions(invalidList).Any(s=>s.Valid),"list missing manifest");
        var forged=image.DeepClone().AsObject();
        forged["sha256"]=other;
        Reject("wrong digest",()=>SupplyReviewData.VerifiedPng(forged,selected with{Sha=other},session));
        foreach(string? value in new string?[]{null,other}) {
            var changed=image.DeepClone().AsObject();
            changed["manifestSha"]=value;
            Reject("same PNG, different manifest",()=>SupplyReviewData.VerifiedPng(changed,selected,session));
            changed=report.DeepClone().AsObject();
            changed["manifestSha"]=value;
            Reject("same session, different manifest",()=>SupplyReviewData.Parse(changed,session));
        }
        sample["partial"]=true;
        sample["reads"]=2;
        var legacy=SupplyReviewData.Sessions(list).Single();
        Reject("discarded tail mismatch",()=>SupplyReviewData.Parse(report,legacy));
        var partial=report.DeepClone().AsObject();
        partial["partial"]=true;
        partial["reads"]=2;
        Check(SupplyReviewData.Parse(partial,legacy).Frames.Length==1,"legacy discarded tail");

        void BadFrame(string name,Action<JsonObject> edit) {
            var bad=report.DeepClone().AsObject();
            edit(bad["frames"]![0]!.AsObject());
            Reject(name,()=>SupplyReviewData.Parse(bad,session));
        }
        BadFrame("unknown phase",x=>x["phase"]="local");
        BadFrame("conflicting label",x=>x["label"]="confirmed");
        BadFrame("absent peer clock",x=>x["seconds"]=null);
        BadFrame("zero peer clock",x=>x["seconds"]=0);
        BadFrame("late peer clock",x=>x["seconds"]=31);
        BadFrame("slot zero",x=>x["taken"]=new JsonArray(0));
        BadFrame("slot seven",x=>x["taken"]=new JsonArray(7));
        BadFrame("duplicate slot",x=>x["taken"]=new JsonArray(1,1));
        BadFrame("four occupied",x=>x["taken"]=new JsonArray(1,2,3,4));
        frame["phase"]="preparation";
        frame["label"]="整备画面";
        frame["seconds"]=215;
        Reject("slots outside peer",()=>SupplyReviewData.Parse(report,session));
        frame["taken"]=new JsonArray();
        Check(SupplyReviewData.Parse(report,session).Frames.Length==1,"preparation clock");
        BadFrame("late preparation clock",x=>x["seconds"]=216);

        JsonObject Shot(int i,int ms,string phase="peer",int sec=20,params int[] slots) {
            var taken=new JsonArray();
            foreach(var slot in slots)taken.Add(slot);
            string label=phase switch {
                "peer"=>"队友决策中","supply_unknown"=>"补给轮次待核对","unknown"=>"画面待核对",
                "return_to_decision"=>"回到决策提示","conflict"=>"其他页面或提示冲突",
                "preparation"=>"整备画面","unscanned"=>"可查看原图",_=>throw new Exception()
            };
            var item=new JsonObject{["index"]=i,["readMs"]=ms,["phase"]=phase,["label"]=label,
                ["taken"]=taken,["seconds"]=null,["sha256"]=i.ToString("x64")};
            if(phase=="peer")item["seconds"]=sec;
            return item;
        }
        SupplyReviewData.Result Review(params JsonObject[] input) {
            var data=report.DeepClone().AsObject();
            var entries=new JsonArray();
            int reviewed=0;
            foreach(var original in input){
                var item=original.DeepClone().AsObject();
                item["file"]=$"frame-{entries.Count:000}.png";
                if(item["phase"]!.GetValue<string>()!="unscanned")reviewed++;
                entries.Add(item);
            }
            int reads=input[^1]["index"]!.GetValue<int>();
            data["frames"]=entries;data["reads"]=reads;data["saved"]=input.Length;
            data["reviewed"]=reviewed;data["elapsedMs"]=5000;
            return SupplyReviewData.Parse(data,session with{Reads=reads,Saved=input.Length,ElapsedMs=5000});
        }
        bool None(params JsonObject[] entries)=>Review(entries).NextFocus(-1)==-1;
        JsonObject FullScan(int count) {
            var result=report.DeepClone().AsObject();
            var rows=new JsonArray();
            for(int i=0;i<count;i++){
                var row=Shot(i+1,500*i,i==0?"conflict":"unknown");
                row["file"]=$"frame-{i:000}.png";
                row["promptHint"]=i==0;
                rows.Add(row);
            }
            result["scanMode"]="all";
            result["saved"]=count;result["reads"]=count;result["reviewed"]=count;
            result["elapsedMs"]=45000;
            result["frames"]=rows;
            return result;
        }
        foreach(int count in new[]{1,14,15,90}){
            var selectedScan=session with{Saved=count,Reads=count,ElapsedMs=45000};
            var input=FullScan(count);
            var scan=SupplyReviewData.Parse(input,selectedScan,true);
            Check(scan.Frames.Length==count&&scan.Summary.Contains("逐帧")&&scan.NextFocus(-1)==0&&
                  scan.Frames[0].Focus.Contains("确认提示")&&scan.Frames[0].Slots.Contains("无法确认"),
                  "full scan with manual prompt "+count);
            Reject("all as quick",()=>SupplyReviewData.Parse(input,selectedScan));
            void BadScan(string name,Action<JsonObject> change){
                var copy=input.DeepClone().AsObject();
                change(copy);
                Reject(name,()=>SupplyReviewData.Parse(copy,selectedScan,true));
            }
            BadScan("missing mode",p=>p.Remove("scanMode"));
            BadScan("bad mode",p=>p["scanMode"]="All");
            BadScan("wrong manifest",p=>p["manifestSha"]=other);
            BadScan("short scan",p=>p["reviewed"]=count-1);
            BadScan("no prompt flag",p=>p["frames"]![0]!.AsObject().Remove("promptHint"));
            BadScan("non boolean prompt",p=>p["frames"]![0]!["promptHint"]=1);
            BadScan("foreign frame",p=>p["frames"]![0]!["session"]=other[..32]);
            BadScan("unscanned frame",p=>{
                var row=p["frames"]![0]!;
                row["phase"]="unscanned";row["label"]="可查看原图";row["promptHint"]=false;
            });
            if(count>1)BadScan("prompt outside conflict",p=>p["frames"]![1]!["promptHint"]=true);
        }
        Reject("quick as all",()=>SupplyReviewData.Parse(report,session,true));
        var mixedMode=report.DeepClone().AsObject();
        mixedMode["scanMode"]=null;
        Reject("null scanMode on quick",()=>SupplyReviewData.Parse(mixedMode,session));
        BadFrame("prompt flag on quick",x=>x["promptHint"]=false);
        var focused=Shot(1,0,"conflict");
        focused["promptHint"]=true;
        var focusedReview=Review(focused,Shot(2,500,"unscanned"));
        Check(focusedReview.Summary.Contains("确认文字 1 张 · 整备 0 张")&&
              focusedReview.Frames[0].Slots.Contains("无法确认道具到账"),"prompt alone is not a receipt");
        var paired=Review(focused,Shot(2,500,"preparation"));
        Check(paired.Summary.Contains("后续整备 +")&&paired.Summary.Contains("不能证明入库"),
              "locate later preparation without inferring a receipt");
        var secondPrompt=Shot(2,500,"conflict");
        secondPrompt["promptHint"]=true;
        Check(Review(Shot(1,0,"preparation"),secondPrompt).Summary.Contains("之后未定位整备"),
              "an earlier preparation cannot satisfy the last prompt");
        Check(Review(focused,Shot(2,2000,"preparation")).Summary.Contains("记录间隔")&&
              Review(focused,Shot(3,500,"preparation")).Summary.Contains("记录间隔")&&
              Review(focused,Shot(2,500,"unscanned"),Shot(3,750,"preparation")).Summary.Contains("未核对画面"),
              "gap, skipped read and unchecked interval");
        foreach(var phase in new[]{"unknown","conflict"})
            Check(Review(focused,Shot(2,500,phase),Shot(3,750,"preparation")).Summary.Contains("未核对画面"),
                  "intervening phase " + phase);
        Check(Review(Shot(1,0,"preparation")).Summary.Contains("未定位确认文字"),
              "preparation alone");
        Check(paired.Summary.Contains("确认文字 1 张 · 整备 1 张")&&paired.Summary.Contains("请核对本人回合")&&
              paired.Summary.Contains("装备栏变化")&&!paired.Summary.Contains("已到账"),"review clues require inspection");
        var unrelated=Shot(2,500,"preparation");
        unrelated["session"]=other[..32];
        Check(Review(Shot(1,0),unrelated).Summary.Contains("确认文字 0 张 · 整备 0 张"),
              "unbound preparation excluded from summary");
        Check(focusedReview.NextFocus(-1)==0&&focusedReview.Frames[0].Focus.Contains("确认提示")&&
              focusedReview.Frames[0].Slots.Contains("无法确认")&&focusedReview.Summary.Contains("已抽检"),
              "quick prompt is only a location for review");
        foreach(var phase in new[]{"peer","preparation","unknown","supply_unknown","return_to_decision","unscanned"}){
            var badPrompt=Shot(1,0,phase);
            badPrompt["promptHint"]=true;
            Reject("quick prompt outside conflict "+phase,()=>Review(badPrompt));
        }
        foreach(JsonNode? flag in new JsonNode?[]{false,"true",null,1}){
            var badPrompt=focused.DeepClone().AsObject();
            badPrompt["promptHint"]=flag;
            Reject("quick invalid prompt flag",()=>Review(badPrompt));
        }
        var foreignPrompt=focused.DeepClone().AsObject();
        foreignPrompt["session"]=other[..32];
        Reject("foreign quick prompt",()=>Review(foreignPrompt));
        var a=Shot(1,0,"peer",20,1);
        var b=Shot(2,500,"peer",20,1,4);
        var c=Shot(3,1000,"preparation");
        var focus=Review(a,b,c);
        Check(focus.NextFocus(-1)==0&&focus.NextFocus(0)==1&&focus.NextFocus(1)==2&&
              focus.NextFocus(2)==0,"focus order and wrap");
        Check(focus.Frames[0].Focus.Contains("变化前")&&focus.Frames[1].Focus.Contains("变化后")&&
              focus.Frames[2].Focus.Contains("整备"),"peer change and return to prep");
        Check(focus.NextFocus(-2)==-1&&focus.NextFocus(3)==-1,"stale focus index");
        Check(focus.Frames[1].Sha==b["sha256"]!.GetValue<string>()&&
              focus.Frames[1].File=="frame-001.png","focus preserves verified lookup");
        Check(focus.Adjacent(-1,1)==-1&&focus.Adjacent(0,-1)==-1&&focus.Adjacent(2,1)==-1&&
              focus.Adjacent(3,-1)==-1,"no implicit first image or cycling");
        Check(focus.Adjacent(0,0)==-1&&focus.Adjacent(0,2)==-1&&focus.Adjacent(2,-2)==-1,
              "manual review moves one photo at a time");
        Check(focus.Timing(-1)==""&&focus.Timing(3)==""&&focus.Timing(0).Contains("首张")&&
              focus.Timing(2).Contains("末张"),"edge timing");
        var one=Review(a);
        Check(one.Adjacent(0,-1)==-1&&one.Adjacent(0,1)==-1&&one.Timing(0).Contains("首张")&&
              one.Timing(0).Contains("末张"),"one picture");
        var again=Review(a,b,c);
        Check(focus.Matches(focus.Owner,1,focus.Frames[1]),"bound request");
        Check(!focus.Matches(again.Owner,1,focus.Frames[1])&&!focus.Matches(focus.Owner,1,again.Frames[1])&&
              !focus.Matches(focus.Owner,2,focus.Frames[1])&&!focus.Matches(null,1,focus.Frames[1])&&
              !focus.Matches(focus.Owner,-1,null)&&!focus.Matches(focus.Owner,3,null),
              "stale session, prior analysis, changed selection or unloaded");
        var all=Review(Enumerable.Range(1,90).Select(n=>Shot(n,(n-1)*50,n<=14?"peer":"unscanned")).ToArray());
        int current=0;
        for(int i=0;i<90;i++){
            var row=all.Frames[current];
            Check(current==i&&all.Matches(all.Owner,i,row)&&row.File==$"frame-{i:000}.png"&&
                  row.Sha==(i+1).ToString("x64")&&row.Ms==i*50,"full forward order "+i);
            current=all.Adjacent(current,1);
        }
        Check(current==-1&&all.Timing(14).Contains("未抽检")&&all.Timing(14).Contains("50 ms")&&
              all.Frames[14].Slots.Contains("未抽检"),"all 76 unscanned frames accessible without implying a read");
        current=89;
        for(int i=89;i>=0;i--){
            Check(current==i&&all.Matches(all.Owner,i,all.Frames[current]),"full reverse order "+i);
            current=all.Adjacent(current,-1);
        }
        Check(current==-1&&all.NextFocus(-1)==-1,"manual paging independent from focus");
        Reject("reversed clock",()=>Review(Shot(1,700),Shot(2,500)));
        Reject("reversed reading sequence",()=>Review(a,Shot(3,500),Shot(2,600),Shot(4,700)));
        Reject("duplicate reading sequence",()=>Review(a,Shot(1,500),Shot(3,600)));
        Check(Review(a,Shot(2,0)).Timing(0).Contains("同一时刻"),"equal timestamps separated");
        Check(Review(a,Shot(2,2000)).Timing(1).Contains("长间隔"),"large gap shown");
        Check(Review(a,c).Timing(1).Contains("读取不连续"),"omitted reads shown");
        Check(Review(a,Shot(2,500,"peer",22,1,4)).Timing(1).Contains("读秒冲突"),"clock boundary");
        Check(Review(a,Shot(2,500,"peer",20,4)).Timing(1).Contains("占格冲突"),"inconsistent occupancy");
        var foreign=b.DeepClone().AsObject();
        foreign["session"]=other[..32];
        var mixed=Review(a,foreign,c);
        Check(!mixed.Matches(mixed.Owner,1,mixed.Frames[1])&&mixed.Adjacent(0,1)==-1&&
              mixed.Adjacent(2,-1)==-1&&mixed.Adjacent(1,1)==-1&&mixed.Timing(1).Contains("隔离")&&
              mixed.Timing(0).Contains("会话不符"),"never page across another session");
        var changedRound=b.DeepClone().AsObject();
        changedRound["round"]=2;
        Check(Review(a,changedRound,c).Timing(1).Contains("范围变化"),"round metadata boundary");
        Check(Review(Shot(1,0,"supply_unknown")).NextFocus(-1)==0,"uncertain turn alone");
        var uncertain=Review(a,Shot(2,500,"supply_unknown"),c);
        Check(uncertain.Frames.All(f=>f.Focus!=""),"context before and after uncertain turn");
        var prompt=Review(a,Shot(2,500,"return_to_decision"),c);
        Check(prompt.NextFocus(-1)==0&&prompt.NextFocus(0)==1&&prompt.NextFocus(1)==0&&
              prompt.Frames[2].Focus=="","return prompt stops supply continuity");
        Check(None(Shot(1,0,"preparation"),b),"new supply cannot imply earlier supply");
        Check(None(a,Shot(2,500,"peer",20,1)),"stable slots");
        Check(None(Shot(1,0,"peer",20,1,4),Shot(2,500,"peer",20,4,1)),"sorted slot comparison");
        Check(None(a,Shot(2,500,"peer",20,2)),"reversed occupancy");
        Check(None(a,Shot(2,500,"peer",22,1,4)),"clock disagreement");
        Check(None(a,Shot(2,500,"peer",20,1),Shot(3,1000,"peer",20,1,4)),"cumulative expiry conflict");
        Check(None(a,Shot(2,0,"preparation")),"zero duration");
        Check(None(a,Shot(2,2000,"preparation")),"two second cutoff");
        Check(Review(a,Shot(2,1999,"preparation")).NextFocus(-1)==0,"inside gap boundary");
        Check(None(a,c),"collapsed repeat read");
        foreach(var gap in new[]{"unknown","unscanned","conflict"}){
            var hole=Review(a,Shot(2,500,gap),c);
            Check(hole.NextFocus(-1)==-1&&hole.Frames.Length==3&&hole.Frames[1].File=="frame-001.png",
                  "manual timeline through "+gap);
            Check(hole.Adjacent(0,1)==1&&hole.Adjacent(2,-1)==1&&hole.Frames[1].BreakBefore!=""&&
                  hole.Frames[2].BreakBefore!="","manual paging with both boundaries "+gap);
        }
        var repeated=Shot(3,1000,"peer",19,1,4);
        repeated["sha256"]=a["sha256"]!.DeepClone();
        Check(Review(a,b,repeated,Shot(4,1500)).Timing(3).Contains("重复画面"),"repeated image discontinues timing");
        Check(None(a,Shot(2,500,"peer",20,1),repeated,Shot(4,1500,"preparation")),"repeat image cuts both sides");
        var gapTurn=Review(a,Shot(3,3000,"supply_unknown"));
        Check(gapTurn.NextFocus(-1)==1&&gapTurn.NextFocus(1)==1&&gapTurn.Frames[0].Focus=="",
              "uncertain standalone after time and index gap");
        foreach(var key in new[]{"session","game","round"}){
            var left=a.DeepClone().AsObject();
            var right=b.DeepClone().AsObject();
            if(key=="session"){left[key]=id;right[key]=other[..32];}
            else {left[key]=1;right[key]=2;}
            Check(None(left,right),"scope changed "+key);
            right.Remove(key);
            Check(None(left,right),"scope missing "+key);
        }
        var invalid=b.DeepClone().AsObject();
        invalid["seconds"]=null;
        Reject("invalid candidate never returned",()=>Review(a,invalid,c));
        Check(None(Shot(1,0,"unknown")),"manual only");
        return checks;
    }
}
'@
$source = $fixture.Replace('// INSERT_DATA_CLASS',$classes[0].ToString())
$source = $source.Replace('// INSERT_LIST_CALLBACKS',$callbacks)
$refs = [List[MetadataReference]]::new()
$runtime = [IO.Path]::GetDirectoryName([object].Assembly.Location)
foreach ($lib in 'System.Private.CoreLib','System.Runtime','System.Collections','System.Linq','System.IO.FileSystem.DriveInfo',
         'System.Text.Json','System.Memory','System.Security.Cryptography','System.Runtime.InteropServices') {
    $refs.Add([MetadataReference]::CreateFromFile((Join-Path $runtime "$lib.dll")))
}
$options = [CSharpCompilationOptions]::new([OutputKind]::DynamicallyLinkedLibrary).WithConcurrentBuild($false).WithNullableContextOptions([NullableContextOptions]::Enable)
$trees = [SyntaxTree[]]@([CSharpSyntaxTree]::ParseText($source))
$test = [CSharpCompilation]::Create('Review'+[guid]::NewGuid().ToString('N'),$trees,$refs,$options)
$buffer = [IO.MemoryStream]::new()
try {
    $emitted = $test.Emit($buffer)
    if (!$emitted.Success) {
        $errors = $emitted.Diagnostics | Where-Object Severity -eq Error | Select-Object -First 12
        throw ($errors -join [Environment]::NewLine)
    }
    $type = [Reflection.Assembly]::Load($buffer.ToArray()).GetType('ReviewTests')
    $checks = $type.GetMethod('Run').Invoke($null,$null)
} finally {
    $buffer.Dispose()
}
[ordered]@{ Checks=$checks; Passed=$true } | ConvertTo-Json -Compress
