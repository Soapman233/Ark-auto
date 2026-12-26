"""Build a local, read-only summary of ArkHarness N16–N20 decision logs."""
import json
import math
import os
from collections import Counter
from pathlib import Path
import re
from statistics import median
import tempfile

ROOT = Path(__file__).resolve().parents[1]
KIT = Path(".runtime/ark-kit/ArkHarness")
LOGS = KIT / "logs/live/alpha-ark"
CONFIG = KIT / "engines/newsim-lifted/data/versions/act3autochess-v3_1_1/config.json"
FULL = Path(".runtime/ark-full/ArkHarness")
STRONG_LOGS = FULL / "logs/live/strong"
SOURCES = {"alpha-ark": LOGS, "strong": STRONG_LOGS}
MODEL_NAMES = {"alpha-ark": "AlphaArk", "strong": "Strong"}
OUTPUT = Path("runs/ladder")
MODES = ("mode_multi_funny", "mode_multi_normal", "mode_multi_hard", "mode_multi_abyss")
# ArkHarness/harness/core/checkpoint.py checks for 3 seconds remaining before an action.
GUARD_MS = 3000
FLAGS = {"stop": "停止", "prep cutoff": "整备截断", "reconnect": "重连",
         "ready unverified": "就绪未核实", "shop observation warning": "商店识别警告"}
ACTIONS = {"buy": "购买", "refresh": "刷新", "sell": "卖出", "offer": "奖励",
           "field": "上场", "bench": "下场", "equip": "装备", "card": "选卡",
           "freeze": "锁店", "level": "升级", "end": "结束", "ready": "就绪",
           "move": "移动", "command": "指令", "destroy": "销毁", "other": "其他"}
ALIASES = {"choice": "card", "reward": "offer", "levelUp": "level"}


def obj(x):
    return x if isinstance(x, dict) else {}


def number(x):
    return type(x) in (int, float) and 0 <= x <= 1e12 and math.isfinite(x)


def stats(values):
    data = sorted(x for x in values if number(x))
    return {"count": len(data), "median": round(median(data), 2) if data else None,
            "p95": data[math.ceil(.95 * len(data))-1] if data else None,
            "max": data[-1] if data else None}


def action_kind(row):
    # Clock overrides pop actionId before logging. Prefer the command actually
    # issued to the original (possibly superseded) model proposal.
    command = obj(row.get("command")).get("name")
    strong = obj(obj(row.get("strong")).get("action")).get("t")
    alpha = obj(obj(row.get("alphaArk")).get("action")).get("kind")
    if type(row.get("actionId")) is not int and not (strong or command or alpha):
        return None
    key = (command or strong) if (strong or row.get("decisionSource")) else (alpha or command)
    key = key.removeprefix("g.") if isinstance(key, str) else ""
    key = ALIASES.get(key, key)
    return key if key in ACTIONS else "other"


def observations(rows, receipt):
    # The same last-read value can be reused for multiple moves. These samples
    # describe the inputs to actions; only ready receipts count actual reads.
    screens, seconds = [], []
    for row in rows:
        timing = obj(row.get("screenTiming"))
        if number(timing.get("ms")) and type(timing.get("incremental")) is bool:
            screens.append((timing["incremental"], timing["ms"]))
        left = row.get("timeLeftSec")
        if type(left) in (float, int) and -3600 <= left <= 3600:
            seconds.append(left)
    counters = {k: receipt.get(k) for k in ("fastReads", "fullReads")}
    if not all(type(n) is int and n >= 0 for n in counters.values()):
        counters = dict(fastReads=None, fullReads=None)
    return {**counters, "screenSamples": screens, "screenTiming": screen_stats(screens),
            "profileStats": profile_counters(rows, receipt),
            "clockActions": sum(r.get("decisionSource") == "clock" for r in rows),
            "clockLayoutSkips": sum(obj(obj(r.get("result")).get("layout")).get("skipped") == "clock" for r in rows),
            "timeLeftSec": {"last": seconds[-1] if seconds else None, "min": min(seconds, default=None),
                            "count": len(seconds)}}


def profile_counters(rows, receipt):
    data = obj(receipt.get("performance"))
    if data.get("profile") not in ("lean", "capture", "baseline"):
        return None
    def count(source, name):
        x = source.get(name)
        return x if type(x) is int and 0 <= x <= 100000 else 0
    inventories = [obj(obj(row.get("result")).get("inventory")) for row in rows
                   if row.get("decision") in ("prep start", "holdings refresh")]
    return dict(profile=data["profile"], sameFrameHits=count(data,"sameFrameHits"),
                skippedLayoutPng=count(data,"skippedLayoutPng"),
                savedLayoutPng=count(data,"savedLayoutPng"),
                handSlots=sum(count(inv,"handFrameSlots") for inv in inventories),
                rackSlots=sum(count(inv,"rackFrameSlots") for inv in inventories),
                rewardBatches=sum(count(inv,"recruitments") > 1 for inv in inventories),
                fills=sum(row.get("placementGuard") in ("cycle","vacancy") and
                          obj(row.get("command")).get("name")=="move" for row in rows))


def screen_stats(samples):
    return {"ms": stats(ms for _, ms in samples),
            "incremental": stats(ms for fast, ms in samples if fast),
            "full": stats(ms for fast, ms in samples if not fast)}


def screenshot(root, folder, row, rnd):
    name = obj(row.get("battleLayout")).get("screenshot") or row.get("screenshot")
    if not isinstance(name, str) or not re.fullmatch(
            rf"battle-layout-g{folder.name[4:]}-r{rnd:02d}-[0-9]+\.png", name):
        return None
    path = folder / name
    if path.is_symlink() or not path.is_file() or path.resolve().parent != folder:
        return None
    return Path(os.path.relpath(path, root / OUTPUT)).as_posix()


def workload(rows):
    counts = Counter()
    scans, layouts = [], []
    for row in rows:
        kind = action_kind(row)
        if kind:
            counts[kind] += 1
        receipt = obj(row.get("result"))
        if row.get("decision") in ("prep start", "holdings refresh") and number(receipt.get("scanMs")):
            scans.append(receipt["scanMs"])
        layout = obj(receipt.get("layout"))
        if row.get("action") == "end" and number(layout.get("totalMs")):
            layouts.append(layout["totalMs"])
    return {"actionKinds": dict(counts), "actions": sum(counts.values()),
            "scanMs": sum(scans) if scans else None, "layoutMs": sum(layouts) if layouts else None}


def prep_intervals(rows):
    """Keep intervening events to separate reward/roster work from ordinary actions."""
    intervals = []
    previous, refresh, reward = None, False, False
    for row in rows:
        kind = row.get("decision")
        refresh |= kind == "holdings refresh"
        reward |= kind == "recruitment reward"
        if kind != "prep":
            continue
        now = row.get("t")
        if number(previous) and number(now) and now > previous:
            intervals.append({"ms": round(1000 * (now - previous), 2),
                              "refresh": refresh, "reward": reward})
        previous, refresh, reward = now, False, False
    return intervals


def read_game(root, path, tables, model):
    # Read a single snapshot. Never acquire a lock, tail the writer, or touch the checkpoint.
    events = []
    skipped = 0
    for raw in path.read_bytes().splitlines():
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
            if not isinstance(row, dict):
                raise ValueError
        except (ValueError, UnicodeError):
            skipped += 1
            continue
        events.append(row)
    modes = set()
    for row in events:
        for mode in (obj(row.get("action")).get("mode"),
                     obj(obj(row.get("state")).get("config")).get("modeId"),
                     obj(row.get("result")).get("modeId")):
            if isinstance(mode, str) and mode.startswith("mode_"):
                modes.add(mode)
    if len(modes) != 1 or not re.fullmatch(r"mode_single_(1[6-9]|20)", next(iter(modes))):
        return None
    started = next((r["t"] for r in events if r.get("decision") == "match start" and number(r.get("t"))), None)
    if started is None:
        started = next((r["t"] for r in events if number(r.get("t"))), math.inf)
    level = int(modes.pop().split("_")[-1])
    groups, current, outcome, passed, stage = {}, None, None, None, None
    extra_stops = 0
    ended = False
    for row in events:
        decision = row.get("decision")
        result = obj(row.get("result"))
        if decision == "match end":
            ended = True
            if result.get("outcome") in ("completed", "interrupted"):
                outcome = result["outcome"]
                n = result.get("passedRounds")
                if type(n) is int and 0 <= n <= 15:
                    passed = n
                break
        match = obj(obj(row.get("state")).get("match"))
        stage_id = match.get("stageId") or obj(row.get("battleLayout")).get("stageId")
        if isinstance(stage_id, str) and re.fullmatch(r"act3autochess_m\d{2}", stage_id):
            stage = int(stage_id[-2:])
        rnd = row.get("round") or match.get("round")
        if type(rnd) is int and 1 <= rnd <= 15:
            current = rnd
        elif decision not in FLAGS:
            continue
        if current is None:
            extra_stops += int(decision == "stop")
            continue
        groups.setdefault(current, []).append(row)
    rounds = []
    for rnd, rows in sorted(groups.items()):
        tags = [r.get("decision") for r in rows]
        ready = [i for i, tag in enumerate(tags) if tag == "starting battle"]
        end = ready[-1] if ready else len(rows)
        prior = tags[:end]
        receipt = obj(rows[end].get("result")) if ready else {}
        elapsed = receipt.get("activePrepMs")
        elapsed = elapsed if number(elapsed) else None
        flags = {k: tags.count(k) for k in FLAGS}
        reasons = [FLAGS[k] for k in ("stop", "prep cutoff", "reconnect", "ready unverified") if k in prior]
        if "prep start" not in prior and (ready or ended):
            reasons.append("缺少整备开头")
        if prior.count("prep start") > 1 or len(ready) > 1:
            reasons.append("重复整备")
        if ready and elapsed is None:
            reasons.append("缺少计时")
        if ready and elapsed is not None and "prep start" in prior:
            # The ready receipt itself arrives after the timer stops. Compare
            # only earlier action receipts to detect an unlogged timer reset.
            times = [r.get("t") for r in rows[prior.index("prep start"):end] if number(r.get("t"))]
            if times and (max(times)-min(times))*1000 > elapsed+2:
                reasons.append("计时未覆盖整备前段")
        valid = bool(ready) and not reasons
        costs = {}
        for mode, table in tables.items():
            budget = table["rounds"].get(str(rnd))
            spare = round(budget*1000-elapsed, 2) if valid and budget else None
            costs[mode] = {"prepTime": budget, "remainingMs": spare}
        image = next((link for r in reversed(rows) if (link := screenshot(root, path.parent, r, rnd))), None)
        inferences = [r["inferMs"] for r in rows if number(r.get("inferMs"))]
        # Adjacent action receipts include the next scan, decision and gesture.
        # Do not bridge a restart, an unknown timestamp or a battle transition.
        gaps = prep_intervals(rows[prior.index("prep start"):end]) if valid else []
        rounds.append({"round": rnd, "startedBattle": bool(ready), **workload(rows), **observations(rows, receipt),
                       "prepGaps": gaps,
                       "deployments": tags.count("deployment"), "inferMs": stats(inferences),
                       "totalInferMs": round(sum(inferences), 2) if inferences else None,
                       "samples": inferences, "activePrepMs": elapsed, "comparable": valid,
                       "flags": flags, "excludedReasons": reasons, "budgets": costs, "image": image})
    return {"game": path.parent.name, "model": model, "runId": f"{model}/{path.parent.name}",
            "started": started, "level": level, "map": stage, "matchEnd": ended,
            "outcome": outcome, "passedRounds": passed, "rounds": rounds,
            "unassignedStops": extra_stops, "skippedLines": skipped, **aggregate(rounds, extra_stops)}


def aggregate(rounds, extra_stops=0):
    receipts = [r for r in rounds if r["fastReads"] is not None]
    seconds = [r["timeLeftSec"] for r in rounds if r["timeLeftSec"]["count"]]
    intervals = [x for r in rounds for x in r["prepGaps"]]
    long_gaps = [x for x in intervals if x["ms"] > 5000]
    return {"roundCount": len(rounds), "battleStarts": sum(r["startedBattle"] for r in rounds),
            "actionCount": sum(r["actions"] for r in rounds),
            "inferMs": stats(x for r in rounds for x in r["samples"]),
            "prepGapMs": stats(x["ms"] for x in intervals),
            "regularGapMs": stats(x["ms"] for x in intervals if not x["refresh"] and not x["reward"]),
            "longGaps": {"count": len(long_gaps), "refresh": sum(x["refresh"] for x in long_gaps),
                         "both": sum(x["refresh"] and x["reward"] for x in long_gaps)},
            "activePrepMs": stats(r["activePrepMs"] for r in rounds if r["comparable"]),
            "screenTiming": screen_stats([x for r in rounds for x in r["screenSamples"]]),
            "readReceipts": len(receipts),
            "fastReads": sum(r["fastReads"] for r in receipts) if receipts else None,
            "fullReads": sum(r["fullReads"] for r in receipts) if receipts else None,
            "clockActions": sum(r["clockActions"] for r in rounds),
            "clockLayoutSkips": sum(r["clockLayoutSkips"] for r in rounds),
            "timeLeftSec": {"min": min((x["min"] for x in seconds), default=None),
                            "last": seconds[-1]["last"] if seconds else None, "count": sum(x["count"] for x in seconds)},
            "stops": extra_stops+sum(r["flags"]["stop"] for r in rounds),
            "cutoffs": sum(r["flags"]["prep cutoff"] for r in rounds)}


def summarize(games):
    rows = [r for game in games for r in game["rounds"]]
    won = sum(g["outcome"] == "completed" for g in games)
    lost = sum(g["outcome"] == "interrupted" for g in games)
    budgets = {}
    for mode in MODES:
        margins = [r["budgets"][mode]["remainingMs"] for r in rows if r["budgets"][mode]["remainingMs"] is not None]
        budgets[mode] = {"count": len(margins), "over": sum(x < 0 for x in margins),
                         "tight": sum(0 <= x <= GUARD_MS for x in margins), "minimumMs": min(margins, default=None)}
    return {"games": len(games), "wins": won, "losses": lost, "unconfirmed": len(games)-won-lost,
            "budgets": budgets, **aggregate(rows, sum(g["unassignedStops"] for g in games))}


def budget_tables(path):
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    tables = {}
    for key in MODES:
        mode = config["modes"][key]
        tables[key] = {"name": mode["name"], "rounds": {
            r: v["prepTime"] for r, v in mode["rounds"].items() if number(v.get("prepTime"))}}
    return tables


def build_report(root=ROOT):
    root = root.resolve()
    games, table_sets = [], {}
    for model, folder in SOURCES.items():
        config = root / folder.parents[2] / CONFIG.relative_to(KIT)
        if config.is_file():
            table_sets[model] = budget_tables(config)
    if not table_sets:
        raise FileNotFoundError("未找到多人整备时间配置")
    tables = next(iter(table_sets.values()))
    for model, folder in SOURCES.items():
        for file in (root/folder).glob("game*/decisions.jsonl"):
            if not re.fullmatch(r"game[0-9]+", file.parent.name) or file.resolve() != file:
                continue
            match = read_game(root, file, table_sets.get(model, tables), model)
            if match:
                games.append(match)
    games.sort(key=lambda g: (g["started"], int(g["game"][4:]), g["model"]))
    summary = summarize(games)
    by_model = {model: summarize([g for g in games if g["model"] == model]) for model in SOURCES}
    levels = {str(k): summarize([g for g in games if g["level"] == k]) for k in range(16, 21)}
    for game in games:
        del game["started"]
        for row in game["rounds"]:
            del row["samples"], row["screenSamples"], row["prepGaps"]
    return {"summary": summary, "byModel": by_model, "levels": levels, "games": games,
            "prepTimes": tables, "guardMs": GUARD_MS}


def fmt(x):
    return "—" if x is None else str(x)


def secs(x):
    return "—" if x is None else f"{x / 1000:.2f}"


def pair(a, b):
    return f"{fmt(a)} / {fmt(b)}" if a is not None or b is not None else "—"


def read_details(s):
    timing = s["screenTiming"]
    return [pair(s["fastReads"], s["fullReads"]),
            pair(timing["incremental"]["median"], timing["full"]["median"]),
            pair(timing["ms"]["median"], timing["ms"]["p95"]),
            pair(s["clockActions"], s["clockLayoutSkips"]),
            pair(s["timeLeftSec"]["min"], s["timeLeftSec"]["last"])]


def table_row(fields):
    return "| "+" | ".join(map(str, fields))+" |"


def render(report):
    s = report["summary"]
    names = [v["name"] for v in report["prepTimes"].values()]
    groups = [(MODEL_NAMES[k], group) for k, group in report["byModel"].items() if group["games"]]
    lines = ["# 卫戍协议实机记录 · 规程 16 至 20", "",
             f"已确认 {s['wins']} 局通关、{s['losses']} 局未通关，另有 {s['unconfirmed']} 局待确认。"
             f"已记录 {s['battleStarts']} 个回合开战，其中 {s['activePrepMs']['count']} 个有完整整备计时。", "",
             "## 按模型区分实机表现", "",
             "各组来自不同对局，覆盖的规程、地图和回合可能不同。下表仅描述已记录样本。", "",
             "| 模型 | 通关 / 未通关 / 待确认 | 推理次数 | 推理中位 / P95（毫秒） | 完整回合 | 整备中位 / P95（秒） | 停止 / 截断 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, group in groups:
        infer, prep = group["inferMs"], group["activePrepMs"]
        lines.append(table_row([name, f"{group['wins']} / {group['losses']} / {group['unconfirmed']}",
                                infer["count"], pair(infer["median"], infer["p95"]), prep["count"],
                                pair(secs(prep["median"]), secs(prep["p95"])), pair(group["stops"], group["cutoffs"])]))
    read_header = ("增量 / 完整读取次数 | 增量 / 完整中位（毫秒） | 读屏中位 / P95（毫秒） | "
                   "时钟改选 / 跳过布阵 | 演练余时最低 / 最近（秒） |")
    lines.extend(["", "| 模型 | "+read_header, "| --- | ---: | ---: | ---: | ---: | ---: |"])
    for name, group in groups:
        lines.append(table_row([name, *read_details(group)]))
    lines.extend(["", "| 模型 | 整备操作间隔样本 | 中位（秒） | P95（秒） |",
                  "| --- | ---: | ---: | ---: |"])
    for name, group in groups:
        gap = group["prepGapMs"]
        lines.append(table_row([name, gap["count"], secs(gap["median"]), secs(gap["p95"])]))
    lines.extend(["", "间隔取同一完整整备回合内相邻两条操作回执的时间差，包含其间的识别、决策、操作和等待。"
                  "首个动作前的等待和提交就绪不在间隔内。"])
    lines.extend(["", "| 模型 | 超过 5 秒 | 其中有库存复核 | 同时有复核和招募奖励 | 无上述事件时的中位 / P95（秒） |",
                  "| --- | ---: | ---: | ---: | ---: |"])
    for name, group in groups:
        slow, regular = group["longGaps"], group["regularGapMs"]
        lines.append(table_row([name, slow["count"], slow["refresh"], slow["both"],
                                pair(secs(regular["median"]), secs(regular["p95"]))]))
    profiles = {}
    for game in report["games"]:
        for row in game["rounds"]:
            profile = row.get("profileStats")
            if profile and row["comparable"]:
                profiles.setdefault((game["model"],profile["profile"]),[]).append(row)
    if profiles:
        lines.extend(["", "## 运行配置与性能", "",
                      "仅统计带配置回执的完整整备回合。补位统计发出的指令，合批统计一次复核含多个招募奖励的次数。",
                      "", "| 模型 | 配置 | 回合 | 整备中位 / P95（秒） | 同帧复用 | 手牌 / 装备格 | 合批 | 补位 | 省略布阵图 |",
                      "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for (model, name), selected in profiles.items():
            prep = stats(row["activePrepMs"] for row in selected)
            totals = Counter()
            for row in selected:
                totals.update({k:v for k,v in row["profileStats"].items() if type(v) is int})
            lines.append(table_row([MODEL_NAMES[model],name,len(selected),pair(secs(prep["median"]),secs(prep["p95"])),
                                    totals["sameFrameHits"],pair(totals["handSlots"],totals["rackSlots"]),
                                    totals["rewardBatches"],totals["fills"],totals["skippedLayoutPng"] if name=="lean" else "—"]))
    lines.extend(["", "## 进度", "", "| 规程 | 通关 | 未通关 | 待确认 | 记录回合 | 开战 | 动作 | 完整计时 | 停止 | 截断 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for lvl, a in report["levels"].items():
        fields = [a[k] for k in ("wins", "losses", "unconfirmed", "roundCount", "battleStarts", "actionCount")]
        lines.append(f"| N{lvl} | "+" | ".join(map(str, fields+[a["activePrepMs"]["count"], a["stops"], a["cutoffs"]]))+" |")
    lines.extend(["", "## 多人模式整备预算对照", "",
                  "按每回合的多人配置时限减去本次单人整备用时。负值表示超出时限，余量不超过 3 秒时可能触发操作保护。此处未实测多人匹配、联防和网络等待。", "",
                  "| 模型 | 模式 | 可比较回合 | 超出时限 | 余量 0 至 3 秒 | 最小余量（秒） |", "| --- | --- | ---: | ---: | ---: | ---: |"])
    for model, group in groups:
        for key, name in zip(MODES, names):
            t = group["budgets"][key]
            lines.append(table_row([model, name, t["count"], t["over"], t["tight"], secs(t["minimumMs"])]))
    close = []
    for game in report["games"]:
        for row in game["rounds"]:
            margins = [b["remainingMs"] for b in row["budgets"].values() if b["remainingMs"] is not None]
            if margins and min(margins) <= GUARD_MS:
                close.append((min(margins), game, row))
    if close:
        lines.extend(["", "## 需要优先提速的回合", "",
                      "按四档最小余量从低到高排列。扫描取整备开头和库存复查的 scanMs，布阵取结束整备回执的 layout.totalMs。分项仅列已有计时，不能推算全部手势或网络耗时。", "",
                      "| 对局 | 回合 | 最小余量（秒） | 推理合计（秒） | 扫描（秒） | 末段布阵（秒） | 动作明细 |",
                      "| --- | ---: | ---: | ---: | ---: | ---: | --- |"])
        for margin, game, row in sorted(close, key=lambda x: x[0]):
            kinds = "、".join(f"{ACTIONS[k]} {v}" for k, v in row["actionKinds"].items()) or "—"
            lines.append(f"| N{game['level']} {MODEL_NAMES[game['model']]} {game['game']} | {row['round']} | {secs(margin)} | "
                         f"{secs(row['totalInferMs'])} | {secs(row['scanMs'])} | {secs(row['layoutMs'])} | {kinds} |")
    lines.extend(["", "## 读表说明", "",
                  "- 仅统计确认规程为 16 至 20 的单人日志。只有 match end 明确记录 completed 或 interrupted 才计入胜负，同一局只计一次。程序停止不代表对局失败。",
                  "- 动作按决策记录计数，包括选卡、整备、时钟改选和结束整备。部署记录另列，可能与动作重叠。推理耗时取 inferMs，单位为毫秒。P95 取最近秩。",
                  "- 读取次数累计已有就绪回执中的 fastReads 和 fullReads。读屏耗时按动作关联的最近一次 screenTiming.ms 统计，按 incremental 分组。连续移动可复用同一次读取，因此耗时样本数可能大于读取次数。",
                  "- 演练余时取动作决策时的 timeLeftSec，尚未扣除本次执行耗时。时钟改选统计 decisionSource 为 clock 的动作，跳过布阵另计。早期日志缺少部分计时字段。",
                  "- 整备用时取 starting battle 的 activePrepMs，计至提交就绪前，包含识别、决策和操作。断点后的数字只代表已计时片段，不补算停机间隔，排除在整备统计与预算对照之外。",
                  "- 四列多人对照均为「时限 / 余量」，单位为秒。「—」表示没有对应回合或不可比较。画面链接指向本机日志最后保存的布阵帧，不含结算原图。"])
    for game in report["games"]:
        outcome = {"completed": "通关", "interrupted": "未通关"}.get(game["outcome"], "结算待确认")
        lines.extend(["", f"## N{game['level']} · {MODEL_NAMES[game['model']]} · {game['game']} · {outcome}", "",
                      f"地图 #{fmt(game['map'])}，结算通过回合 {fmt(game['passedRounds'])}。"
                      f"记录 {game['actionCount']} 个动作，停止 {game['stops']} 次，截断 {game['cutoffs']} 次。", ""])
        if game["skippedLines"]:
            lines.extend([f"本次读取跳过 {game['skippedLines']} 条不完整日志。", ""])
        lines.extend(["| 回合 | 动作 | 部署 | 推理中位 / P95 | 整备秒 | "+" | ".join(names)+" | 记录 | 画面 |",
                      "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |"])
        for row in game["rounds"]:
            infer = row["inferMs"]
            labels = list(row["excludedReasons"])
            for k, v in row["flags"].items():
                if v and FLAGS[k] not in labels:
                    labels.append(FLAGS[k]+(f" ×{v}" if v>1 else ""))
            if not row["startedBattle"]:
                labels.append("无就绪回执")
            elif not row["comparable"]:
                labels.append("片段不比较")
            budgets = [f"{fmt(x['prepTime'])} / {secs(x['remainingMs'])}" for x in row["budgets"].values()]
            frame = f"[布阵]({row['image']})" if row["image"] else "—"
            cols = [row["round"], row["actions"], row["deployments"],
                    f"{fmt(infer['median'])} / {fmt(infer['p95'])}", secs(row["activePrepMs"]), *budgets,
                    "、".join(labels) or "已就绪", frame]
            lines.append(table_row(cols))
        if game["readReceipts"] or game["screenTiming"]["ms"]["count"] or game["timeLeftSec"]["count"] or game["clockActions"]:
            lines.extend(["", "### 本局读屏与时钟记录", "", "| 回合 | "+read_header,
                          "| --- | ---: | ---: | ---: | ---: | ---: |"])
            for row in game["rounds"]:
                lines.append(table_row([row["round"], *read_details(row)]))
    return "\n".join(lines)+"\n"


def write_report(root=ROOT):
    report = build_report(root)
    dest = root/OUTPUT
    dest.mkdir(parents=True, exist_ok=True)
    for name, text in (("report.json", json.dumps(report, ensure_ascii=False, indent=2)+"\n"),
                       ("report.md", render(report))):
        with tempfile.NamedTemporaryFile(mode="w", dir=dest, encoding="utf8", delete=False) as tmp:
            tmp.write(text)
        os.replace(tmp.name, dest/name)
    return report


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="从本机日志刷新 N16 至 N20 脱敏报告")
    parser.add_argument("--model", choices=SOURCES, help="仅在终端打印指定模型的汇总，报告文件仍保留全部模型")
    requested = parser.parse_args().model
    report = write_report()
    print(json.dumps(report["byModel"][requested] if requested else report["summary"], ensure_ascii=False))
