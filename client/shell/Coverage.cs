using System.Text.Json;

namespace ArkAuto;

// Optional offline measurements shipped with the shell. Never sent to the controller.
internal sealed record CommandSummary(int Decoded,int Blocked,bool Complete);
internal sealed record CandidateStats(string Batch,int Samples,int N,int Changed,int Both,int FormedBoth,int Max,bool Pass,
    string? Phase=null,bool? BatchPass=null,CommandSummary? Commands=null,CommandSummary? Trace=null)
{
    public string Summary=>$"训练样本 {Samples} 条　干预 {Changed}/{N}　双通 {Both}/{N}　成型且双通 {FormedBoth}/{N}　主盟约最高 {Max} 层";
    public string Status=>Pass?"通过离线筛选":"未通过筛选";

    public static Dictionary<string,CandidateStats> Read(string root)
    {
        var file=new FileInfo(Path.Combine(root,"client/data/coverage.json"));
        try{
            return file.Exists&&file.Length<=256*1024?Parse(File.ReadAllText(file.FullName)):[];
        }catch(Exception e) when(e is IOException or UnauthorizedAccessException){return [];}
    }

    static readonly JsonSerializerOptions Options=new(){
        PropertyNamingPolicy=JsonNamingPolicy.CamelCase,RespectRequiredConstructorParameters=true
    };
    internal static Dictionary<string,CandidateStats> Parse(string json)
    {
        Dictionary<string,CandidateStats> result=new();
        try{
            using var doc=JsonDocument.Parse(json);
            var root=doc.RootElement;
            if(root.ValueKind!=JsonValueKind.Object||!root.TryGetProperty("schema",out var schema)||
               schema.ValueKind!=JsonValueKind.Number||!schema.TryGetInt32(out var version)||version!=1||
               !root.TryGetProperty("styles",out var rows)||rows.ValueKind!=JsonValueKind.Object)return [];
            foreach(var row in rows.EnumerateObject()){
                CandidateStats? s;
                try{s=row.Value.Deserialize<CandidateStats>(Options);}
                catch(JsonException){continue;}
                if(s==null||string.IsNullOrWhiteSpace(s.Batch)||s.Batch.Length>64||s.Batch.Any(char.IsControl)||
                   s.Samples<0||s.N<=0||s.Changed<0||s.Changed>s.N||s.Both<0||s.Both>s.N||
                   s.FormedBoth<0||s.FormedBoth>s.Both||s.Max is <0 or >999||
                   s.Phase is not (null or "valid" or "test")||(s.Phase==null)!=(s.BatchPass==null)||
                   s.BatchPass==true&&!s.Pass||
                   s.Commands is { } c&&(c.Decoded<0||c.Blocked<0||(long)c.Decoded+c.Blocked>2L*s.N||
                       c.Complete&&(c.Blocked!=0||c.Decoded<2))||
                   s.Trace is { } t&&(t.Decoded<0||t.Blocked<0||t.Complete&&(t.Blocked!=0||t.Decoded<2)))continue;
                if(!result.TryAdd(row.Name,s))return [];
            }
        }catch(Exception e) when(e is JsonException or InvalidOperationException){return [];}
        return result;
    }
}
