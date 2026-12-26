"""Read-only v040 four-seat reward audit. No client, controller or model imports.

python -B tools/desktop_reward_chains.py
The sole output is the v041 chains report. Run from this checkout with the
archived Match records. Historical desktop logs are optional and kept separate.
"""
from collections import Counter
from hashlib import sha256
from itertools import groupby
import json
from math import ceil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs/desktop"
SOURCE = RUNS / "assessment040/simulation/ec778ad98343"
OUTPUT = RUNS / "assessment041/rewards/chains.json"
KIT = ROOT / ".runtime/ark-full/ArkHarness"
RULES = "client/data/joint-reserves.json"
ARMS = ("standard", "planned", "specialist")
STYLES = {"court": "mode_multi_normal", "leithanien": "mode_multi_funny"}
PICKS = {"offer", "skipOffer"}
SCAN = 30  # desktop_clock.PrepClock.recovery_reserve minimum incremental read


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def ms(value):
    return round(value * 1000)


def sec(value):
    return value / 1000


def describe(values):
    values = sorted(values)
    if not values:
        return {"count": 0}
    return dict(count=len(values), min=values[0], p50=values[ceil(.5*len(values))-1],
                p95=values[ceil(.95*len(values))-1], max=values[-1])


def verify_clock(row):
    """Reconstruct the cold clock independently in integer milliseconds."""
    left = ms(row["limit"]) - 11823
    credit = 0
    for a in row["actions"]:
        pending = a["offerCount"] > 0
        reward = a["name"] in PICKS
        require(pending == bool(a.get("origin")) and not (reward and not pending), "offer flag")
        require(not (a["canEnd"] and pending) and 0 <= a["slotCount"] <= 10, "pre-state")
        require(ms(a["at"]) == left and a["budget"] >= a["cost"], "clock before action")
        require(a["bundled"] == (reward and credit > 0) == (a["cost"] == 0), "merge credit")
        credit = credit - 1 if a["bundled"] else 2 if a["cost"] == 27 else 0
        left -= ms(a["cost"])
    require(ms(row["beforeEnd"]) == left, "clock before end")
    if row["exit"] != "ready":
        left -= 6800
    for steps in (row["steps"], row["extra"]):
        if steps:
            left -= 4000 + (steps-1)*3100
    require(ms(row["left"]) == left and ms(row["margin"]) == left-ms(row["reserve"]), "end clock")


def chains(actions):
    """A chain spans every contiguous pending pre-state, even across non-picks."""
    i = 0
    for pending, group in groupby(actions, lambda a: a["offerCount"] > 0):
        seq = list(group)
        if pending:
            prior = actions[i-1] if i else None
            prefix = prior["name"] if prior else "roundStart"
            if prefix in ("equip", "sell"):
                prefix += "/" + prior["id"]
            other = [a for a in seq if a["name"] not in PICKS]
            elapsed = sum(ms(a["cost"]) for a in seq)
            total = elapsed + (ms(prior["cost"]) if prior else 0)
            yield dict(start=i, stop=i+len(seq), preceding=prefix, peakQueue=max(a["offerCount"] for a in seq),
                       pendingSec=sec(elapsed), withPrecedingSec=sec(total),
                       vsBudgetSec=sec(total-ms(prior["budget"])) if prior else None,
                       interleaved=Counter(a["name"] for a in other),
                       interleavedSec=sec(sum(ms(a["cost"]) for a in other)),
                       fullBefore=bool(prior and not prior["slotCount"]),
                       minFree=min(a["slotCount"] for a in seq),
                       origins=[a["origin"] for a in seq if a["name"] in PICKS])
        i += len(seq)


def inspect(row, arm, ids):
    verify_clock(row)
    actions = row["actions"]
    spans = list(chains(actions))
    candidates = []
    for i, a in enumerate(actions):
        if a["name"] != "equip" or a["slotCount"] or not a["canEnd"] or a["id"] not in ids:
            continue
        headroom = ms(a["at"]) - ms(row["reserve"]) - ms(a["budget"])
        span = next((c for c in spans if c["start"] == i+1), None)
        candidates.append(dict(index=i, item=a["id"], at=a["at"], budget=a["budget"],
                               headroomSec=sec(headroom), followedByOffer=bool(span),
                               numericGuard=arm != "standard" and 0 < headroom <= ms(SCAN)))
    tags = []
    if row["margin"] < 0:
        tags.append("reserveShortfall")
    if arm != "standard" and any((c["vsBudgetSec"] or 0) > 0 for c in spans):
        tags.append("chainOverBudget")
    if any(a["name"] == "buy" and not a["slotCount"] for a in actions):
        tags.append("buyWithFullHand")
    if any(c["interleaved"] for c in spans):
        tags.append("nonPickWhilePending")
    if any(c["numericGuard"] for c in candidates):
        tags.append("numericGuard")
    if candidates:
        tags.append("fullHandAwardOrGrant")
    if any(a["name"] in PICKS and not a["slotCount"] for a in actions):
        tags.append("pickWithFullHand")
    if spans and not spans[0]["start"]:
        tags.append("pendingAtRoundStart")
    return dict(row, spans=spans, candidates=candidates, tags=tags)


def summarize(rows):
    actions = [a for r in rows for a in r["actions"]]
    pending = [a for a in actions if a["offerCount"]]
    picks = [a for a in pending if a["name"] in PICKS]
    other = [a for a in pending if a["name"] not in PICKS]
    full = [a for a in actions if not a["slotCount"]]
    spans = [s for r in rows for s in r["spans"]]
    interleaved = [s for s in spans if s["interleaved"]]
    candidates = [c for r in rows for c in r["candidates"]]
    result = dict(games=sum(r["round"] == 1 for r in rows), rounds=len(rows), actions=len(actions),
                  shortfalls=sum(r["margin"] < 0 for r in rows), expired=sum(r["left"] <= 0 for r in rows),
                  unready=sum(not r["ready"] for r in rows), chainStops=sum("chainStop" in r for r in rows),
                  buys=sum(a["name"] == "buy" for a in actions),
                  merges=sum(a["name"] == "buy" and a["cost"] == 27 for a in actions))
    result["fullHand"] = dict(
        rounds=sum(any(not a["slotCount"] for a in r["actions"]) for r in rows),
        actions=len(full), byName=Counter(a["name"] for a in full),
        buysByType=Counter(a["id"].split("_")[1] for a in full if a["name"] == "buy"),
        knownAwardOrGrantCanEnd=Counter(c["item"] for c in candidates),
        numericGuard=sum(c["numericGuard"] for c in candidates),
        guardedWithoutImmediateOffer=sum(c["numericGuard"] and not c["followedByOffer"] for c in candidates))
    result["items"] = dict(buys=sum(a["name"] == "buy" and a["id"].startswith("chess_item_") for a in actions),
                           equips=sum(a["name"] == "equip" for a in actions),
                           pendingEquip=Counter(a["id"] for a in other if a["name"] == "equip"))
    result["pending"] = dict(
        rounds=sum(bool(r["spans"]) for r in rows), actions=len(pending),
        byQueueLength=Counter(a["offerCount"] for a in pending),
        offers=sum(a["name"] == "offer" for a in picks), skips=sum(a["name"] == "skipOffer" for a in picks),
        bundled=sum(a["bundled"] for a in picks), byOrigin=Counter(a["origin"] for a in picks),
        fullPicks=sum(not a["slotCount"] for a in picks),
        nonPicks=len(other), nonPicksFull=sum(not a["slotCount"] for a in other),
        nonPicksByName=Counter(a["name"] for a in other), nonPickSec=sec(sum(ms(a["cost"]) for a in other)))
    result["chains"] = dict(
        count=len(spans), preceding=Counter(s["preceding"] for s in spans),
        multiplePicks=sum(len(s["origins"]) > 1 for s in spans),
        overBudget=sum((s["vsBudgetSec"] or 0) > 0 for s in spans),
        interleaved=len(interleaved), interleavedPreceding=Counter(s["preceding"] for s in interleaved),
        chargedSec=describe(s["withPrecedingSec"] for s in spans),
        interleavedSec=describe(s["withPrecedingSec"] for s in interleaved))
    result["timing"] = dict(marginSec=describe(r["margin"] for r in rows),
                            rewardRoundMarginSec=describe(r["margin"] for r in rows if r["spans"]),
                            interleavedMarginSec=describe(r["margin"] for r in rows if "nonPickWhilePending" in r["tags"]))
    result["taggedRounds"] = Counter(t for r in rows for t in r["tags"])
    return result


def archived():
    """Same dated log subset as tests/test_desktop_clock.py. No account fields."""
    paths = [("pc", KIT/f"logs/live/alpha-ark/game{i:02}/decisions.jsonl") for i in (0, 2, 3, 4, 5)]
    paths.append(("mumu", RUNS/"joint034-live-01-c/live/alpha-ark/game00/decisions.jsonl"))
    result = []
    for source, path in paths:
        entry = dict(platform=source, file=path.relative_to(ROOT).as_posix(), available=path.is_file())
        result.append(entry)
        if not entry["available"]:
            continue
        data = path.read_bytes()
        rows = [json.loads(line) for line in data.splitlines() if line.strip()]
        measurements, scans, rewards, prep, incomplete = [], [], [], [], []
        for i, r in enumerate(rows):
            kind, receipt = r.get("decision"), r.get("result") or {}
            if kind == "recruitment reward":
                rewards.append(r)
            if (kind == "prep start" and receipt.get("boardSource") == "screen"
                    and receipt.get("applied") is not False
                    and {"hand", "temp", "board"} <= (receipt.get("reads") or {}).keys()
                    and 0 < (receipt.get("scanMs") or 0) <= (receipt.get("prepMs") or 0)):
                scans.append(dict(round=r.get("round"), prepMs=receipt["prepMs"], scanMs=receipt["scanMs"]))
            if kind != "prep":
                continue
            prep.append(r)
            if r["command"]["name"] != "buy" or receipt.get("submitted") is not True:
                continue
            n = 0
            for nxt in rows[i+1:]:
                if nxt.get("decision") in ("stop", "prep start", "match end", "starting battle"):
                    break
                if nxt.get("round") != r["round"]:
                    continue
                if nxt.get("decision") == "recruitment reward":
                    n += 1
                if nxt.get("decision") == "prep":
                    if n:
                        timed = "timeLeftSec" in r and "timeLeftSec" in nxt
                        gap = r["timeLeftSec"]-nxt["timeLeftSec"] if timed else nxt["t"]-r["t"]
                        measurements.append(dict(round=r["round"], rewards=n, seconds=round(gap, 2),
                                                 basis="decisionCountdown" if timed else "receiptTimestamp"))
                    n = 0
                    break
            if n:
                incomplete.append(dict(round=r["round"], rewards=n))
        submitted = [r["result"]["receipt"] for r in rewards if (r["result"].get("receipt") or {}).get("submitted")]
        def full(rows):
            return sum(len(hand) == 10 and None not in hand
                       for hand in (r["state"]["self"]["hand"] for r in rows))
        entry.update(sha256=digest(data), modes=Counter(r["state"]["config"]["modeId"] for r in prep),
                     commands=Counter(r["command"]["name"] for r in prep),
                     prep=len(prep), fullPrep=full(prep), rewards=len(rewards), fullReward=full(rewards),
                     submittedByKind=Counter(r["kind"] for r in submitted),
                     submittedFree=sum(r.get("price") == 0 for r in submitted),
                     buyToNextPrep=measurements, withoutNextPrep=incomplete, screenReads=scans)
    return result


def case(row):
    """The seed field is authoritative. A fresh filename is only a search start."""
    keep = ("file", "batch", "style", "seed", "arm", "round", "tags", "reserve", "left", "margin",
            "ready", "exit", "spans", "candidates")
    details = {k: row[k] for k in keep}
    # Include a minimal contiguous trace for each anomalous segment.
    include = {s["start"]-1 for s in row["spans"]} | {c["index"] for c in row["candidates"]}
    details["trace"] = [dict(index=i, **a) for i, a in enumerate(row["actions"])
                        if a["offerCount"] or i in include or (a["name"] == "buy" and not a["slotCount"])]
    return details


def verify_stats(reference, rows, by_arm):
    require(reference["live"] is False and reference["deviceInputs"] == 0
            and reference["budget"] == "cold-estimate", "not a cold replay")
    require(sorted(reference["seeds"]) == sorted(r["seed"] for r in rows
                                                if r["arm"] == "standard" and r["round"] == 1), "seed mismatch")
    for arm in ARMS:
        for key in ("games", "rounds", "actions", "buys", "merges", "chainStops", "shortfalls", "expired", "unready"):
            require(reference["byArm"][arm][key] == by_arm[arm][key], f"{arm} {key} mismatch")


def summarize_arms(rows):
    return {arm: summarize([r for r in rows if r["arm"] == arm]) for arm in ARMS}


def audit():
    report = read(SOURCE/"report.json")
    signature = report["signature"]
    require(digest(json.dumps(signature, separators=(",", ":")).encode())[:12] == SOURCE.name, "run signature")
    require(digest((ROOT/RULES).read_bytes()) == signature[RULES], "v040 reward rules changed")
    rules = read(ROOT/RULES)
    ids = set(rules["rewardItems"] + rules["grantItems"])
    catalog = KIT/"data/catalog-newsim.json"
    items = read(catalog)["raw"]["items"]
    groups, records, manifest = {}, [], {}
    for batch in ("fresh", "replay"):
        groups[batch] = {}
        for style, mode in STYLES.items():
            folder = SOURCE/batch/style
            subset = []
            for path in sorted(folder.glob("[0-9]*.json")):
                data = path.read_bytes()
                record = json.loads(data)
                file = path.relative_to(SOURCE).as_posix()
                seed = record["seed"]
                require(record["signature"] == signature and record["style"] == style, file)
                require(0 <= seed-int(path.stem) < (500 if batch == "fresh" else 1), file)
                games = record["games"]
                require(set(games) == set(ARMS), file)
                manifest[file] = digest(data)
                for arm, game in games.items():
                    require(game["arm"] == arm and game["opening"] == games["standard"]["opening"]
                            and game["opening"]["modeId"] == mode and len(game["logs"]) == len(game["rounds"]), file)
                    for i, row in enumerate(game["logs"], 1):
                        require(row["round"] == i, file)
                        subset.append(dict(inspect(row, arm, ids), batch=batch, style=style, file=file, seed=seed, arm=arm))
            stats = summarize_arms(subset)
            summary = read(folder/f"summary-{len(subset_seeds(subset))}.json")
            require(summary["signature"] == signature, "summary signature")
            verify_stats(summary, subset, stats)
            groups[batch][style] = stats
            records.extend(subset)
    by_arm = summarize_arms(records)
    require(len(subset_seeds(records)) == len(manifest) == len(report["seeds"]), "duplicate or missing seed")
    verify_stats(report, records, by_arm)
    selected = [case(r) for r in records if r["tags"]]
    rerun = {}
    for r in selected:
        if r["arm"] == "standard":
            continue
        for tag in r["tags"]:
            rerun.setdefault(tag, set()).add(r["seed"])
    used = {a["id"] for r in records for a in r["actions"] if a["name"] == "equip" and a["id"] in ids}
    return dict(
        source=SOURCE.relative_to(ROOT).as_posix(), signature=signature, files=len(manifest),
        manifestSHA256=digest(json.dumps(manifest, sort_keys=True).encode()),
        catalogSHA256=digest(catalog.read_bytes()), itemNames={k: items[k]["name"] for k in sorted(used)},
        live=False, deviceInputs=0, extraReadSec=SCAN,
        notes=[
            "同种子三臂共享开局，模拟数据按臂分列。file 是搜索起点，复跑使用实际 seed。开局筛选了指挥、盟约和可用核心卡。",
            "记录中 slotCount 是动作前手牌空位，offerCount 是动作前待选队列数。未记录装备架容量、目标 UID、候选明细及每次领取后的完整手牌。",
            "连续 offerCount>0 组成一段，含插入动作。preceding 仅表示相邻动作，roundStart 不归因于上轮。末次动作后的队列没有独立观测。",
            "origin 是来源。寻呼模块提出干员选择，一次性促销券提出装备选择。两者均可显示 item。不能据此识别屏幕奖励类型。",
            "at、left、margin 和 cost 单位为模拟秒，按毫秒复算。27 秒合成已含紧邻的前两次奖励，bundled 扣零。budget 为预留门槛，不能再次扣费。",
            "withPrecedingSec 含前一动作和全部连续待选扣费。vsBudgetSec 为其减去前一动作的预算。margin<0 表示侵占就绪预留，left<=0 才表示模拟耗尽。",
            "cases 仅列标记回合，trace 为原始动作的摘录，索引从零起，stop 不包含在内。chainOverBudget 标签只筛两试验臂，基线未预留额外连锁时间。",
            "numericGuard 仅筛查两试验臂的满手已知奖励装备、canEnd 且 0<at−reserve−budget≤30，未复核实机棋盘、同帧 HUD、UID、回执、延迟学习。不能推演改动后胜负。",
            "模拟可在队列非空时刷新、装备、出售、部署、link。实机应优先识别奖励并核验类型、容量、回合和槽位，禁止将这些动作直接映射为界面点击。不能为清队列盲卖核心卡。",
            "实机动作前检查待确认、重连与未完成回执，误识别或重复帧不得重发。已进入奖励阶段时不可把提前就绪当作清除队列的手段。",
            "archivedDesktop 仅汇总旧日志。screenReads 需包含手牌、暂存与战场读取。buyToNextPrep 按相邻同回合 prep 的倒计时差或回执时间差统计，含识别与衔接。submitted 表示发送记录，无完整到账保证。与模拟时钟及新版设备表现分开解读。"
        ],
        all=summarize(records), byArm=by_arm, groups=groups,
        rerunPlannedOrSpecialist={k: sorted(v) for k, v in sorted(rerun.items())},
        cases=selected, archivedDesktop=archived())


def subset_seeds(rows):
    return {r["seed"] for r in rows}


if __name__ == "__main__":
    result = audit()
    OUTPUT.parent.mkdir(exist_ok=True, parents=True)
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf8")
    print(OUTPUT)
    print(json.dumps(result["rerunPlannedOrSpecialist"], indent=2))
