using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace ArkAuto;

internal static class Strategy
{
    public const string JointDefault = "leithanien";
    public const string StandardHint = "标准模拟禁用「灵巧」，已排除复奏四合院、帕拉斯助力和维多利亚 6222。";
    // These three strict formations require 灵巧. Optional support and a
    // randomly drawn secondary bond do not imply the same restriction.
    public static string StandardIssue(string? modeId, string? styleId) =>
        modeId == "mode_multi_funny" && styleId is ("court" or "assist" or "victoria")
            ? "标准模拟禁用「灵巧」，该流派无法成型" : "";
    public static IEnumerable<JsonObject> StandardChoices(JsonObject pool, JsonArray styles) =>
        Rank(pool,styles,new JsonObject{["modeId"]="mode_multi_funny"})
            .OfType<JsonObject>().Where(row=>row["blocked"]!.ToString().Length==0)
            .Select(row=>row["style"]!.AsObject())
            .Where(s=>s["status"]?.ToString()=="rules"&&s["core"] is JsonArray {Count:>0});
    private static IEnumerable<string> Strings(JsonNode? node) =>
        node is JsonArray array ? array.OfType<JsonValue>().Select(value => value.GetValue<string>()) : [];

    private static bool Flag(JsonObject obj, string name) =>
        obj[name] is JsonValue value && value.TryGetValue<bool>(out var flag) && flag;

    // Match GameData.bondsExclude for the regulation pool. A disabled secondary
    // bond can still have eligible carriers through a different core bond.
    private static (HashSet<string> Units, HashSet<string> Bonds) Availability(
        JsonObject pool, HashSet<string> core, HashSet<string> disabled, HashSet<string> inactive)
    {
        var units = new HashSet<string>();
        var bonds = new HashSet<string>();
        bool Off(string id) => inactive.Contains(id) || disabled.Contains(id);
        foreach (var unit in pool["units"]!.AsArray().OfType<JsonArray>())
        {
            var ids = Strings(unit[1]).ToArray();
            var mains = ids.Where(core.Contains).ToArray();
            if (ids.Length > 0 && (mains.Length > 0 ? mains : ids).All(Off)) continue;
            units.Add(unit[0]!.GetValue<string>());
            foreach (var id in ids)
                if (!inactive.Contains(id) && !(core.Contains(id) && disabled.Contains(id)))
                    bonds.Add(id);
        }
        return (units, bonds);
    }

    public static JsonArray Rank(JsonObject pool, JsonArray styles, JsonObject info)
    {
        var core = Strings(pool["core"]).ToHashSet();
        var disabled = Strings(info["disabled"]).ToHashSet();
        var inactive = Strings(info["static"]).ToHashSet();
        if (info["modeId"] is JsonNode modeId)
            inactive.UnionWith(Strings(pool["modes"]?[modeId.ToString()]));
        var (units, bonds) = Availability(pool, core, disabled, inactive);
        var owned = Strings(info["owned"]).ToHashSet();
        var borrowed = Strings(info["borrowed"]).ToHashSet();
        var commander = info["commander"]?.ToString();
        var known = Flag(info, "known");
        var evidence = known || disabled.Count > 0 || inactive.Count > 0 ||
                       !string.IsNullOrEmpty(commander) || owned.Count > 0 || borrowed.Count > 0;
        string BondName(string id) => pool["bonds"]?[id]?.ToString() ?? id;
        var rows = new List<JsonObject>(styles.Count);
        foreach (var style in styles.OfType<JsonObject>())
        {
            var main = style["main"]!.GetValue<string>();
            var primary = BondName(main);
            var preferred = style["commander"]?.ToString();
            var names = Strings(style["core"]).ToArray();
            var present = names.Where(owned.Contains).ToArray();
            var missing = names.Where(n => !owned.Contains(n) && !units.Contains(n)).ToArray();
            var supports = Strings(style["support"]).ToArray();
            var unavailable = supports.Where(id => !bonds.Contains(id)).ToArray();
            var hits = supports.Prepend(main).Where(id => borrowed.Contains(id) && bonds.Contains(id)).ToArray();
            var reasons = new JsonArray();
            var notes = new JsonArray();
            var blocked = StandardIssue(info["modeId"]?.ToString(), style["id"]?.ToString());
            double score = 0;

            if (blocked.Length == 0)
            {
                if (!bonds.Contains(main)) blocked = primary + "无法入池";
                else if (missing.Length > 0 && missing.Length == names.Length) blocked = "核心干员均无法入池";
            }
            if (!string.IsNullOrEmpty(commander) && !string.IsNullOrEmpty(preferred))
            {
                var name = pool["bands"]?[preferred]?.ToString() ?? preferred;
                if (preferred == commander)
                {
                    reasons.Add($"指挥官{name}匹配");
                    score += 26;
                }
                else
                {
                    notes.Add("建议指挥官为" + name);
                    score -= 10;
                }
            }
            if (present.Length > 0)
            {
                reasons.Add("已有" + string.Join("、", present));
                score += present.Length * 14 + 12.0 * present.Length / names.Length;
            }
            if (hits.Length > 0)
            {
                reasons.Add("可借用" + string.Join("、", hits.Select(BondName)));
                score += hits.Contains(main) ? 18 : 8;
            }
            if (missing.Length > 0)
            {
                notes.Add(string.Join("、", missing) + "不在当前牌池");
                score -= 26.0 * missing.Length / names.Length;
            }
            if (unavailable.Length > 0)
            {
                notes.Add(string.Join("、", unavailable.Select(BondName)) + "受限");
                score -= 7 * unavailable.Length;
            }
            if (blocked.Length == 0 && known && missing.Length == 0)
            {
                reasons.Add("核心干员均可入池");
                score += 12;
            }
            if (blocked.Length == 0 && !known && info["scope"]?.ToString() == "core" && core.Contains(main))
            {
                reasons.Add(primary + "主盟约可用");
                score += 8;
            }
            if (blocked.Length == 0 && disabled.Contains(main))
                notes.Add(primary + "在附属禁用栏，仍有其他盟约成员可携带");
            if (!known && evidence) notes.Add("卡池信息不完整");
            if (blocked.Length > 0)
            {
                reasons.Clear();
                score = -1000;
            }
            rows.Add(new JsonObject
            {
                ["style"] = style.DeepClone(), ["index"] = rows.Count, ["blocked"] = blocked,
                ["reasons"] = reasons, ["notes"] = notes, ["score"] = score, ["evidence"] = evidence
            });
        }
        // LINQ's stable sort preserves catalog order when the scores tie.
        return new JsonArray(rows.OrderByDescending(row => row["score"]!.GetValue<double>()).ToArray());
    }

    private static string? JointName(string? id) => id switch
    {
        "mode_multi_funny" => "标准模拟",
        "mode_multi_normal" => "险境模拟",
        "mode_multi_hard" => "绝境模拟",
        "mode_multi_abyss" => "终极模拟",
        _ => null
    };

    public static string ModeName(JsonObject info)
    {
        var id = info["modeId"]?.ToString() ?? "";
        if (id=="mode_training_2") return "入门协议";
        if (JointName(id) is string joint) return joint;
        if (Regex.IsMatch(id, "^mode_single_[0-9]+$")) return "独立模拟 N" + id["mode_single_".Length..];
        return info["mode"]?.ToString() switch
        {
            "solo" => "独立模拟",
            "joint" => "联合模拟",
            _ => "模式未识别"
        };
    }

    public static string LaunchBlock(JsonObject info, JsonObject? live, JsonObject item,
                                     string device, string token, bool equipped)
    {
        if (!equipped) return "本机缺少实机模型或运行环境";
        if (info["guidance"]!=null||live?["guidance"]!=null) return "当前画面仅供查看，不能接管";
        if (item["style"]?["status"]?.ToString() != "rules") return "仅供研究，可加入训练计划";
        if (item["blocked"]?.ToString() is { Length: > 0 } why) return why + "，请切换流派";
        if (info["source"]?.ToString() == "history" || Flag(info, "replay")) return "回放仅供分析，请先读取本局";
        if (live is null || !Flag(live, "ready") || live["device"]?.ToString() != device ||
            live["token"]?.ToString() != token) return "请在游戏整备阶段读取本局";
        var id = live["modeId"]?.ToString() ?? "";
        return live["mode"]?.ToString() switch
        {
            "solo" => Regex.IsMatch(id, "^mode_single_(1[0-9]|20)$") ? "" : "独立模拟支持 N10 至 N20",
            "joint" => JointName(id) is not null ? "" : "未确认联合模拟难度",
            _ => "未确认模拟模式，请重新读取"
        };
    }

    public static JsonObject Combine(JsonObject? previous, JsonObject data, long now)
    {
        var fresh = data.DeepClone().AsObject();
        fresh["source"] = "device";
        fresh["at"] = now;
        if (previous is null || Flag(previous, "replay") || previous["source"]?.ToString() != "device" ||
            !Flag(fresh, "ready") || previous["device"]?.ToString() != fresh["device"]?.ToString() ||
            previous["token"]?.ToString() != fresh["token"]?.ToString() ||
            !long.TryParse(previous["at"]?.ToString(), out var then) || now < then || now - then > 120_000)
            return fresh;

        foreach (var key in new[] { "modeId", "commander", "round" })
            if (previous[key] is JsonNode before && fresh[key] is JsonNode after && before.ToString() != after.ToString())
                return fresh;

        if (previous["borrowed"] is JsonArray { Count: > 0 } borrowed)
        {
            var disabled = Strings(fresh["disabled"]).ToHashSet();
            var retained = new JsonArray();
            foreach (var id in Strings(borrowed))
                if (!disabled.Contains(id)) retained.Add(id);
            fresh["borrowed"] = retained;
        }
        if (Flag(fresh, "known") ||
            (previous["scene"]?.ToString() is not ("briefing" or "matchInfo") && !Flag(previous, "corrected")) ||
            (!Flag(previous, "known") && previous["disabled"] is not JsonArray { Count: > 0 }))
            return fresh;

        fresh["known"] = Flag(previous, "known");
        fresh["scope"] = previous["scope"]?.DeepClone();
        fresh["disabled"] = previous["disabled"]?.DeepClone() ?? new JsonArray();
        fresh["carried"] = true;
        return fresh;
    }
}
