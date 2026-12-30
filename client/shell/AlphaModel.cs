using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text.Json.Nodes;

namespace ArkAuto;

// A request carries an identifier and digest, never a path. Keep the two
// earlier identities stable so their recorded receipts remain readable.
internal static class AlphaModel
{
    internal const string Default="econ-v0.4.0", Previous="econ-v0.3.2", Legacy="econ-v0.3.0";
    internal static readonly IReadOnlyList<string> Choices=Array.AsReadOnly(new[]{Default,Previous,Legacy});
    const string DirectoryName=".runtime/ark-full/ArkHarness/models/alpha-ark";
    internal static string Hash(string id)=>id switch {
        Default=>"fff9ab4cd64867fc10311d0bebe95e0bcd771b8488c649d2595e3241e853af3f",
        Previous=>"2e51dfd217980aad5158dc97c5221c68218aa0aa0d561cb1267a8db8915aa41c",
        Legacy=>"ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131",
        _=>throw new InvalidOperationException("请选择已支持的 AlphaArk 基础模型。")
    };

    internal static string Version(string id)=>id is Default or Previous or Legacy?id["econ-v".Length..]:"";
    internal static string Name(string id)=>Version(id) is {Length:>0} version?"AlphaArk "+version:"";
    static string Text(JsonNode row,string field)=>row[field] is JsonValue v&&v.TryGetValue<string>(out var s)?s:"";
    internal static bool Matches(JsonNode row,string id)=>
        Name(id)!=""&&Text(row,"alphaModel")==id&&Text(row,"alphaModelSha256")==Hash(id);
    internal static bool MatchesReport(JsonNode row,string id)=>
        Matches(row,id)&&row is JsonObject obj&&(!obj.ContainsKey("alphaModelLoaded")||row["alphaModelLoaded"] is JsonValue flag&&
            flag.TryGetValue<bool>(out var loaded)&&(!loaded||Text(row,"model")==Name(id)));

    internal static void Bind(JsonObject input,JsonObject request)
    {
        var id=Default;
        if(input.ContainsKey("alphaModel")||input.ContainsKey("alphaModelSha256")){
            id=Text(input,"alphaModel");
            if(!Matches(input,id))throw new InvalidOperationException("基础模型与确认信息不一致，请重新选择。");
        }
        request["alphaModel"]=id;
        request["alphaModelSha256"]=Hash(id);
    }

    static IEnumerable<(string File,int Bytes,string Digest)> Assets(string id)
    {
        yield return (id,id==Default?7116816:4355592,Hash(id));
        if(id==Default){
            yield return (id+".json",4867,"38fc2d6619bb91cce96203ab951a26ac0dee55e8ebf788a4f21ebe04c718064a");
            yield return ("layer-table-coop-v0.4.0.json",490049,"cdf89a7395c4b94a81dde5e4c9d543aff952c3bfc50193d8f436bc100aa7f596");
            yield return ("layer-table-solo-v0.4.0.json",490368,"9e9f966c00b864904a034e309aeae354ea1d2319c762d2eebbfe169f7aaca17f");
            yield return ("placement-v0.3.0.genrs",9567478,"b3a5b983090815574388e5d53534c6b194c93095cae14b90e76d66c655e1fca6");
        }else{
            yield return (id+".json",2865,"b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6");
        }
    }

    internal static bool Installed(string root)
    {
        foreach(var id in Choices)
            foreach(var asset in Assets(id))
                if(!File.Exists(Path.Combine(root,DirectoryName,asset.File)))return false;
        return true;
    }

    internal static void Verify(string root,string id)
    {
        foreach(var asset in Assets(id)){
            try{
                using var stream=File.OpenRead(Path.Combine(root,DirectoryName,asset.File));
                if(stream.Length==asset.Bytes&&Convert.ToHexStringLower(SHA256.HashData(stream))==asset.Digest)continue;
            }catch(Exception ex) when(ex is IOException or UnauthorizedAccessException){}
            throw new InvalidOperationException(Name(id)+" 文件校验失败（"+asset.File+"），未启动任务。请恢复完整文件。");
        }
    }

    internal static string Summary(JsonNode row)
    {
        if(row["alphaModel"]==null&&row["alphaModelSha256"]==null)return "";
        var id=Text(row,"alphaModel");
        if(!MatchesReport(row,id)||row["unverified"] is {} flagNode&&
           (flagNode is not JsonValue v||!v.TryGetValue<bool>(out var unverified)||unverified))
            return "基础模型回执待核对";
        var name=Name(id);
        if(row["alphaModelLoaded"] is JsonValue flag&&flag.TryGetValue<bool>(out var loaded)&&loaded)
            return Text(row,"model")==name?"已使用 "+name:"基础模型回执待核对";
        return "已请求 "+name+"，尚无推理回执";
    }
}
