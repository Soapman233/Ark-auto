#requires -Version 7.5
using namespace Microsoft.CodeAnalysis
using namespace Microsoft.CodeAnalysis.CSharp
using namespace Microsoft.CodeAnalysis.CSharp.Syntax
using namespace System.Collections.Generic

# Use the host's Roslyn and .NET 9+ runtime. No shell, controller or decoder is loaded.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$file = Join-Path $PSScriptRoot '../client/shell/SupplyReview.cs'
$tree = [CSharpSyntaxTree]::ParseText([IO.File]::ReadAllText($file))
$classes = @($tree.GetRoot().DescendantNodes() | Where-Object {
    $_ -is [ClassDeclarationSyntax] -and $_.Identifier.ValueText -ceq 'SupplyReviewData'
})
if ($classes.Count -ne 1) { throw 'Expected one SupplyReviewData declaration.' }
$fixture = @'
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Text.Json.Nodes;
using System.Security.Cryptography;

// INSERT_DATA_CLASS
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
        var list=Packet();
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
        image["manifestSha"]=manifest;
        image["png"]=png;
        Check(SupplyReviewData.VerifiedPng(image,selected.Sha,session).SequenceEqual(bytes),"preview bytes");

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
        TestFlags("image",image,x=>SupplyReviewData.VerifiedPng(x,selected.Sha,session));
        var invalidList=list.DeepClone().AsObject();
        invalidList["samples"]![0]!.AsObject().Remove("manifestSha");
        Check(!SupplyReviewData.Sessions(invalidList).Any(s=>s.Valid),"list missing manifest");
        Reject("wrong digest",()=>SupplyReviewData.VerifiedPng(image,other,session));
        foreach(string? value in new string?[]{null,other}) {
            var changed=image.DeepClone().AsObject();
            changed["manifestSha"]=value;
            Reject("same PNG, different manifest",()=>SupplyReviewData.VerifiedPng(changed,sha,session));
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
        return checks;
    }
}
'@
$source = $fixture.Replace('// INSERT_DATA_CLASS',$classes[0].ToString())
$refs = [List[MetadataReference]]::new()
$runtime = [IO.Path]::GetDirectoryName([object].Assembly.Location)
foreach ($lib in 'System.Private.CoreLib','System.Runtime','System.Collections','System.Linq',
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
