"""Read a Strong decisions.jsonl snapshot. Output only allow-listed metrics to stdout."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
from statistics import median

if __package__:
    from . import ladder_report as report
else:
    import ladder_report as report


MODE = "mode_multi_abyss"
PREP = ("prep", "move cycle")
BREAKS = {"stop", "prep cutoff", "reconnect", "ready unverified", "pause", "paused",
          "resume", "resumed", "restart", "invalid_line"}
BOUNDARY = ("waiting for battle result", "boss timing", "boss replay input", "match end")
MAX_IDLE_MS = 30000
PERF_KEYS = ("sameFrameHits", "savedLayoutPng", "skippedLayoutPng", "handSlots", "rackSlots",
             "rewardBatches", "boardHints", "boardFrameTiles", "boardFrames", "fills")
obj, number, stats = report.obj, report.number, report.stats


def _round(row):
    n = row.get("round") or obj(obj(row.get("state")).get("match")).get("round")
    return n if type(n) is int and 1 <= n <= 15 else None


def _rows(raw):
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if isinstance(row, dict) and isinstance(row.get("decision"), str):
                yield row
                continue
        except (ValueError, UnicodeError):
            pass
        # A damaged or partially written line also breaks timing continuity.
        yield {"decision": "invalid_line"}


def _snapshot(root, game, offset):
    if not re.fullmatch(r"game[0-9]{2,6}", game):
        raise ValueError("game 必须为 gameNN")
    path = root / report.STRONG_LOGS / game / "decisions.jsonl"
    if path.resolve() != path:
        raise ValueError("不支持重定向日志")
    raw = path.read_bytes()
    if type(offset) is not int or not 0 <= offset <= len(raw):
        raise ValueError("offset 超出文件字节范围")
    # Read the prefix only to identify the regulation and any unfinished round.
    # Never pair a receipt, timer or recommendation across this byte boundary.
    start = offset
    if offset and raw[offset-1:offset] != b"\n":
        cut = raw.find(b"\n", offset)
        start = len(raw) if cut < 0 else cut + 1
    previous = level = None
    for row in _rows(raw[:start]):
        level = _level(row) or level
        previous = _round(row) or previous
    rows = list(_rows(raw[start:]))
    return rows, previous, level, len(raw), start > offset


def _level(row):
    for mode in (obj(row.get("action")).get("mode"), obj(row.get("result")).get("modeId"),
                 obj(obj(row.get("state")).get("config")).get("modeId")):
        if isinstance(mode, str) and re.fullmatch(r"mode_single_([1-9]|1[0-9]|20)", mode):
            return int(mode.rsplit("_", 1)[1])
    return None


def _gap(rnd, previous, row, between, ready):
    tags = Counter(x["decision"] for x in between)
    scans = [obj(x.get("result")).get("scanMs") for x in between if x["decision"] == "holdings refresh"]
    ms = round(1000 * (row["t"] - previous["t"]), 2)
    inference = row.get("inferMs")
    screen = obj(row.get("screenTiming"))
    # Consecutive moves can reuse the same observation. Do not add its time
    # to the interval or claim an exact component breakdown.
    changed = screen != previous.get("screenTiming") and number(screen.get("ms"))
    signals = [label for key, label in (("holdings refresh", "inventory"),
               ("recruitment reward", "reward"), ("shop observation warning", "shop_warning"),
               ("deployment", "deployment")) if tags[key]]
    if changed:
        signals.append("screen_changed")
    if number(inference) and inference >= 1000:
        signals.append("inference")
    return dict(round=rnd, ms=ms, ready=ready, previous=report.action_kind(previous),
                action=report.action_kind(row), refresh=tags["holdings refresh"],
                reward=tags["recruitment reward"], shopWarning=tags["shop observation warning"],
                deployment=tags["deployment"], scanMs=sum(x for x in scans if number(x)) or None,
                signals=signals or ["unattributed"], screenMs=screen["ms"] if changed else None,
                incremental=screen["incremental"] if changed and type(screen.get("incremental")) is bool else None,
                inferMs=inference if number(inference) else None)


def _timing(rnd, rows, inherited):
    previous, last_t, left = None, None, None
    reasons = {"handover"} if inherited else set()
    between, gaps, starts, ready = [], [], [], []
    for i, row in enumerate(rows):
        tag, t = row["decision"], row.get("t")
        if tag in BOUNDARY:
            break
        if tag == "starting battle":
            ready.append(i)
            continue  # ready command receipt follows this marker
        if ready and not (tag in PREP and report.action_kind(row) == "ready"):
            if tag in ("prep start", *PREP):
                reasons.add("repeated_prep")
            previous = None
            continue
        reset = None
        if tag in BREAKS:
            reset = tag
        elif not number(t) or (last_t is not None and t < last_t):
            reset = "timestamp"
        elif (last_t is not None and tag != "prep start" and (t-last_t)*1000 > MAX_IDLE_MS):
            # A long, unaccounted-for silence could be a pause with no stop row.
            measured = sum(x for x in (row.get("inferMs"), obj(row.get("result")).get("scanMs"))
                           if number(x))
            if (t-last_t)*1000 - measured > MAX_IDLE_MS:
                reset = "idle"
        now_left = row.get("timeLeftSec")
        if number(now_left) and left is not None and now_left > left + 2:
            reset = "clock_reset"
        if reset or tag == "prep start":
            previous, between, left = None, [], None
            if reset:
                reasons.add(reset)
            if tag == "prep start":
                starts.append(i)
        last_t = t if number(t) else None
        if tag not in PREP or not number(t):
            between.append(row)
            continue
        if number(now_left):
            left = now_left
        is_ready = report.action_kind(row) == "ready"
        if previous and t > previous["t"]:
            gaps.append(_gap(rnd, previous, row, between, is_ready))
        previous, between = (None if is_ready else row), []

    receipt = obj(rows[ready[0]].get("result")) if ready else {}
    elapsed = receipt.get("activePrepMs")
    if not starts:
        reasons.add("missing_start")
    if not ready:
        reasons.add("missing_ready")
    elif not number(elapsed) or not elapsed:
        reasons.add("missing_timer")
    if len(starts) > 1 or len(ready) > 1:
        reasons.add("repeated_prep")
    if starts and any(r["decision"] in PREP for r in rows[:starts[0]]):
        reasons.add("mid_prep")
    if not reasons:
        times = [x["t"] for x in rows[starts[0]:ready[0]] if number(x.get("t"))]
        if times and (max(times)-min(times))*1000 > elapsed+2:
            # Unknown restart location: no individual gap can be certified.
            reasons.add("timer_reset")
            gaps.clear()
    return receipt, None if reasons else elapsed, sorted(reasons), gaps


def _one_round(rnd, rows, inherited, budget):
    receipt, elapsed, reasons, gaps = _timing(rnd, rows, inherited)
    obs = report.observations(rows, receipt)
    perf = obs["profileStats"]
    if perf:
        threads = obj(receipt.get("performance")).get("modelThreads")
        if type(threads) is int:
            threads = {"intra": threads}
        perf["modelThreads"] = {k: threads[k] for k in ("intra", "inter")
                                if type(obj(threads).get(k)) is int and threads[k] in (1, 2, 4)}
        inv = [obj(obj(r.get("result")).get("inventory")) for r in rows
               if r["decision"] in ("prep start", "holdings refresh")]
        for key in ("boardHints", "boardFrameTiles"):
            perf[key] = sum(x[key] for x in inv if type(x.get(key)) is int and 0 <= x[key] <= 1000)
        perf["boardFrames"] = sum(x.get("boardFrame") is True for x in inv)
    inference = [x["inferMs"] for x in rows if number(x.get("inferMs"))]
    prep = [x for x in rows if x["decision"] in PREP]
    decisions = [x["inferMs"] for x in prep if number(x.get("inferMs"))]
    info = dict(round=rnd, comparable=not reasons, excludedReasons=reasons,
                inferMs=stats(inference), prepInferMs=stats(decisions), prepActions=len(prep),
                prepGapMs=stats(x["ms"] for x in gaps if not x["ready"]),
                readyGapMs=stats(x["ms"] for x in gaps if x["ready"]),
                longGapCount=sum(not x["ready"] and x["ms"] > 5000 for x in gaps),
                activePrepMs=elapsed, budgetMs=budget,
                remainingMs=round(budget-elapsed, 2) if budget and elapsed is not None else None,
                **report.workload(rows), **obs)
    samples = info.pop("screenSamples")
    return info, inference, decisions, gaps, samples


def _summarize(data):
    rounds = [d[0] for d in data]
    all_gaps = [x for d in data for x in d[3]]
    gaps = [x for x in all_gaps if not x["ready"]]
    late = [x for x in gaps if x["ms"] > 5000]
    spares = [r["remainingMs"] for r in rounds if r["remainingMs"] is not None]
    measured = [r["profileStats"] for r in rounds if r["profileStats"]]
    reads = [r for r in rounds if r["fastReads"] is not None]
    return dict(roundCount=len(rounds), comparableRounds=[r["round"] for r in rounds if r["comparable"]],
                actionCount=sum(r["actions"] for r in rounds), prepActions=sum(r["prepActions"] for r in rounds),
                inferMs=stats(x for d in data for x in d[1]), prepInferMs=stats(x for d in data for x in d[2]),
                activePrepMs=stats(r["activePrepMs"] for r in rounds),
                prepGapMs=stats(x["ms"] for x in gaps),
                regularGapMs=stats(x["ms"] for x in gaps if not x["reward"] and not x["refresh"]),
                readyGapMs=stats(x["ms"] for x in all_gaps if x["ready"]),
                longGaps=dict(count=len(late), refresh=sum(bool(x["refresh"]) for x in late),
                              reward=sum(bool(x["reward"]) for x in late),
                              both=sum(bool(x["refresh"] and x["reward"]) for x in late),
                              deployment=sum(bool(x["deployment"]) for x in late),
                              screenChanged=sum(x["screenMs"] is not None for x in late),
                              neither=sum(not (x["refresh"] or x["reward"]) for x in late)),
                budget=dict(count=len(spares), minimumMs=min(spares, default=None),
                            medianMs=median(spares) if spares else None, over=sum(x < 0 for x in spares),
                            tight=sum(0 <= x <= report.GUARD_MS for x in spares)),
                clockActions=sum(r["clockActions"] for r in rounds),
                screenTiming=report.screen_stats([x for d in data for x in d[4]]),
                readReceipts=len(reads),
                fastReads=sum(r["fastReads"] for r in reads) if reads else None,
                fullReads=sum(r["fullReads"] for r in reads) if reads else None,
                performance=dict(receipts=len(measured), profiles=dict(Counter(p["profile"] for p in measured)),
                                 modelThreads={k: sorted({p["modelThreads"][k] for p in measured
                                                         if k in p["modelThreads"]})
                                               for k in ("intra", "inter")},
                                 **{k: sum(p[k] for p in measured) if measured else None for k in PERF_KEYS}))


def _game(root, game, offset, budgets):
    rows, boundary, level, size, split = _snapshot(root, game, offset)
    groups, current, outcome, passed = {}, boundary, None, None
    for row in rows:
        tag = row["decision"]
        level = _level(row) or level
        if tag == "match end":
            result = obj(row.get("result"))
            if result.get("outcome") in ("completed", "interrupted"):
                outcome = result["outcome"]
                n = result.get("passedRounds")
                passed = n if type(n) is int and 0 <= n <= 15 else None
            break
        rnd = _round(row)
        if not rnd and tag not in BREAKS:
            continue
        if rnd and rnd != current and rnd in groups:
            groups[rnd].append({"decision": "restart"})
        current = rnd or current
        if current:
            groups.setdefault(current, []).append(row)
    entries = [_one_round(r, group, r == boundary, budgets.get(str(r))) for r, group in groups.items()]
    doc = dict(game=game, model="Strong", level=level, offset=offset, endOffset=size,
               droppedBoundaryLine=split, skippedLines=sum(r["decision"] == "invalid_line" for r in rows),
               outcome=outcome, passedRounds=passed, budgetMode=MODE, idleThresholdMs=MAX_IDLE_MS,
               summary=_summarize(entries), rounds=[e[0] for e in entries],
               longGaps=[x for e in entries for x in e[3] if x["ms"] > 5000 and not x["ready"]],
               readyLongGaps=[x for e in entries for x in e[3] if x["ms"] > 5000 and x["ready"]])
    return doc, entries


def analyze(game="game02", offset=0, *, baseline=None, root=report.ROOT):
    root = Path(root).resolve()
    config = root / report.FULL / report.CONFIG.relative_to(report.KIT)
    mode = json.loads(config.read_text(encoding="utf-8-sig"))["modes"][MODE]
    budgets = {k: v["prepTime"] * 1000 for k, v in mode["rounds"].items() if number(v.get("prepTime"))}
    doc, current = _game(root, game, offset, budgets)
    doc["comparison"] = None
    if baseline and baseline != game:
        old, history = _game(root, baseline, 0, budgets)
        common = sorted(set(doc["summary"]["comparableRounds"]) & set(old["summary"]["comparableRounds"]))
        if common and doc["level"] and old["level"] == doc["level"]:
            doc["comparison"] = dict(game=baseline, rounds=common,
                current=_summarize([x for x in current if x[0]["round"] in common]),
                baseline=_summarize([x for x in history if x[0]["round"] in common]))
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", default="game02")
    parser.add_argument("--offset", type=int, default=0, help="接管前 decisions.jsonl 的文件字节数")
    parser.add_argument("--baseline", help="仅比较同一规程中双方都有完整计时的回合，例如 game01")
    args = parser.parse_args()
    try:
        doc = analyze(args.game, args.offset, baseline=args.baseline)
    except (OSError, ValueError, KeyError):
        parser.error("请检查 Strong 日志、gameNN、字节偏移和终极模拟配置")
    print(json.dumps(doc, ensure_ascii=True, allow_nan=False))


if __name__ == "__main__":
    main()
