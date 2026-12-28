using System;
using System.IO;
using System.Security.Cryptography;
using System.Text.Json.Nodes;

namespace ArkAuto;

// Only these two packaged economics checkpoints can be selected. A request
// carries an identifier and digest, never an arbitrary directory or filename.
internal static class AlphaModel
{
    internal const string Default="econ-v0.3.2", Previous="econ-v0.3.0";
    const string Schema="b64b91aad4e715c2234b2abe6691124f7758ac757077980a92ee06dbd1fc7de6";
    internal static string Hash(string id)=>id switch {
        Default=>"2e51dfd217980aad5158dc97c5221c68218aa0aa0d561cb1267a8db8915aa41c",
        Previous=>"ada427681431824c859ba67b968232b29745b1d8f49114aec7ba2be34098b131",
        _=>throw new InvalidOperationException("请选择已支持的 AlphaArk 基础模型。")
    };

    internal static string Name(string id)=>id==Default?"AlphaArk 0.3.2":id==Previous?"AlphaArk 0.3.0":"";
    static string Text(JsonNode row,string field)=>row[field] is JsonValue v&&v.TryGetValue<string>(out var s)?s:"";
    internal static bool Matches(JsonNode row,string id)=>
        Name(id)!=""&&Text(row,"alphaModel")==id&&Text(row,"alphaModelSha256")==Hash(id);
    internal static bool MatchesReport(JsonNode row,string id)=>
        Matches(row,id)&&(row["alphaModelLoaded"]==null||row["alphaModelLoaded"] is JsonValue flag&&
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

    internal static void Verify(string root,string id)
    {
        var hash=Hash(id);
        static string Digest(string file){
            using var stream=File.OpenRead(file);
            return Convert.ToHexStringLower(SHA256.HashData(stream));
        }
        var path=Path.Combine(root,".runtime/ark-full/ArkHarness/models/alpha-ark",id);
        try {
            if(Digest(path)==hash&&Digest(path+".json")==Schema)return;
        }catch(Exception ex) when(ex is IOException or UnauthorizedAccessException){}
        throw new InvalidOperationException(Name(id)+" 权重或配置校验失败，未启动任务。请恢复完整文件。");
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
