"""Export one pinned, closed M06 match. No device, OCR, or executable replay.

Run: python -B -X utf8 tools/joint-traces.py
"""
from collections import Counter
import json
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ladder_report import stats
from pc_joint_report import summarize

OUT = ROOT / "runs/desktop-lab/joint-speed"
ARCHIVE = runpy.run_path(str(ROOT / "tools/preset-replay.py"))
IDENTITY = ("mode_multi_abyss", "act3autochess_m06", "band_bonus")
DECISIONS = ("prep", "recruitment reward", "card")
# "starting battle" can be written just before the triggering end/ready
# receipt. Keep that final countdown interval, never its receipt gap.
BREAKS = {"match attached", "prep start", "prep cutoff", "stop"}
ERRORS = {
    "No chess reward entry": "recruitmentEntry",
    "地图未识别或不属于当前模式": "map",
    "No equipment offer could be identified": "equipmentReward",
    "Hand slot 4 could not be read": "handSlot4",
    "Equipment slot 0 could not be read": "equipmentSlot0",
    "The direction picker did not open after releasing the drag": "directionPicker",
}


def verify(rows):
    """Reject mixed identities and partial/wrong slices before writing output."""
    if not rows or rows[-1]["decision"] != "stop":
        raise ValueError("只允许已经停止的历史对局")
    if any(b["t"] < a["t"] for a, b in zip(rows, rows[1:])):
        raise ValueError("日志片段时间错序")
    key = None
    for row in rows:
        if row["decision"] == "match attached":
            res = row["result"]
            if (res["mode"], res["stage"], res["band"]) != IDENTITY:
                raise ValueError("接管信息与 M06 不同")
        if row["decision"] not in DECISIONS:
            continue
        state = row["state"]
        match = state["match"]
        if (state["config"]["modeId"], match["stageId"], state["self"]["bandId"]) != IDENTITY:
            raise ValueError("模式、地图或指挥官不符")
        if row["round"] != match["round"] or not row["alphaArk"]["ok"]:
            raise ValueError("回合或提议无效")
        if row["decision"] == "prep":
            identity = match["bossId"], sorted(match["disabledBonds"])
            if key and identity != key:
                raise ValueError("首领或禁用不一致")
            key = identity


def subset(src, keys):
    return {k: src[k] for k in keys.split() if k in src}


def visible(row):
    """Only game fields available before the logged decision, no raw identifiers."""
    s, rnd = row["state"], row["round"]
    own, match, cfg = s["self"], s["match"], s["config"]
    view = subset(own, "canReady deployCap deployCount funds lp")
    refs = {}
    for area in ("board", "hand", "temp"):
        view[area] = []
        for i, unit in enumerate(own[area]):
            if not unit:
                view[area].append(None)
                continue
            refs[unit["uid"]] = [area, i]
            view[area].append(subset(unit, "kind id items row col dir count"))
    shop = own["shop"]
    view["shop"] = subset(shop, "freeRefreshes frozen level maxLevel refreshPrice rewardPending rewardPhase upgradePrice")
    for name, source in (("slots", shop), ("rewardSlots", shop.get("rewardOffer") or {})):
        slots = source.get("slots")
        view["shop"][name] = [subset(x, "kind id frozen sold price") if x else None for x in slots] if slots is not None else None
    view["bonds"] = []
    for b in own["bonds"]:
        bond = subset(b, "active bondId count tier layers")
        if b.get("layerReadFailed"):
            bond["layers"] = None
        view["bonds"].append(bond)
    if row["decision"] == "card":
        view["cards"] = [subset(x, "id idx kind tier soldOut") if x else None for x in match["sp"]["cards"]]
    view["disabledBonds"] = match.get("disabledBonds")
    view["boss"] = rnd in (cfg.get("bossRound"), cfg.get("hiddenRound"))
    return view, refs


def command(cmd, refs):
    """Replace local piece UIDs by positions in this decision's input only."""
    action = subset(cmd, "name slot dir")
    for key in ("uid", "targetUid", "itemUid"):
        if key in cmd:
            action[{"uid": "piece", "targetUid": "target", "itemUid": "item"}[key]] = refs[cmd[key]]
    if "to" in cmd:
        action["to"] = subset(cmd["to"], "area idx row col")
    return action


def collect(rows):
    """Join only within a contiguous preparation, never across a restart."""
    inputs, labels, scans, layouts, stops = [], [], [], [], []
    prev, previous_t, segment, recent_round = None, None, 0, None
    for row in rows:
        event = row["decision"]
        result = row.get("result") or {}
        if event in BREAKS:
            prev = None
        if row.get("round") is not None:
            recent_round = row["round"]
        if event == "stop":
            reason = next((v for k, v in ERRORS.items() if row["error"].startswith(k)), "other")
            stops.append({"lastObservedRound": recent_round, "reason": reason})
            segment += 1
            recent_round = None
        if event in ("prep start", "holdings refresh"):
            scans.append({"round": row["round"], "kind": event, "scanMs": result["scanMs"],
                          "readAreas": sorted(result["reads"]), "boardSource": result["boardSource"],
                          "previewMs": result.get("previewMs"), "prepMs": result.get("prepMs")})
        if event not in DECISIONS:
            continue
        seq = len(inputs) + 1
        view, refs = visible(row)
        meta = {"seq": seq, "segment": segment, "round": row["round"], "decision": event}
        # The clock was read after inference. Never use this as a pre-model input.
        inputs.append({**meta, "before": view, "clockAfterInferenceSec": row.get("timeLeftSec")})
        issued = command(row["command"], refs)
        proposed = command(row.get("proposedCommand") or row["command"], refs)
        label = {"seq": seq, "proposed": proposed, "issued": issued, "source": row.get("decisionSource", "model"),
                 "inferMs": row["inferMs"], "candidateCount": row["alphaArk"]["count"],
                 "receiptGapMs": None, "nextDecisionGapMs": None, "crossesReadyFloor": None}
        labels.append(label)
        if event != "prep":
            continue
        if "layout" in result:
            layout = result["layout"]
            layouts.append({"seq": seq, "round": row["round"], "totalMs": layout["totalMs"],
                            "steps": [subset(a, "op ms") for a in layout["actions"]]})
        if prev is not None and inputs[prev]["round"] == row["round"]:
            if issued["name"] not in ("ready", "end"):
                labels[prev]["receiptGapMs"] = round(1000 * (row["t"] - previous_t), 2)
            start, end = inputs[prev]["clockAfterInferenceSec"], row.get("timeLeftSec")
            if start is not None and end is not None and start > end >= 0:
                floor = 26 if view["boss"] else 12
                labels[prev]["nextDecisionGapMs"] = round(1000 * (start - end), 2)
                labels[prev]["crossesReadyFloor"] = start > floor >= end
        prev = None if issued["name"] in ("ready", "end") else seq - 1
        previous_t = row["t"]
    return inputs, labels, scans, layouts, stops


def court_observations(prep):
    # Count decision snapshots, not independent opportunities or acquisitions.
    raw = ARCHIVE["KIT"] / "data/catalog-newsim.json"
    chess = json.loads(raw.read_text(encoding="utf-8-sig"))["raw"]["chess"]
    styles = json.loads((ROOT / "client/data/styles.json").read_text(encoding="utf-8-sig"))
    names = next(s["core"] for s in styles if s["id"] == "court")
    counts = {name: {"board": 0, "hand": 0} for name in names}
    sales = []
    for x, y in prep:
        before = x["before"]
        for area in ("board", "hand"):
            present = {chess.get(p["id"], {}).get("name") for p in before[area] if p and p["kind"] == "chess"}
            for name in present.intersection(names):
                counts[name][area] += 1
        if y["issued"]["name"] != "sell":
            continue
        area, i = y["issued"]["piece"]
        name = chess.get(before[area][i]["id"], {}).get("name")
        if name in names:
            sales.append({"seq": x["seq"], "round": x["round"], "name": name, "area": area,
                          "leftSec": x["clockAfterInferenceSec"], "free": before["deployCap"] - before["deployCount"]})
    return {"prepSnapshots": counts, "sales": sales,
            "note": "按决策点计数，持有同名多张只计一次。缺少核心时主动转阵也会撤卖，不据此直接标为错误。"}


def compile_match():
    rows = []
    for name in ARCHIVE["ARCHIVE"]:
        rows.extend(ARCHIVE["archived_rows"](name))
    verify(rows)
    raw = summarize(rows)
    inputs, labels, scans, layouts, stops = collect(rows)
    prep = [(x, y) for x, y in zip(inputs, labels, strict=True) if x["decision"] == "prep"]
    hidden = next(x for x, _ in prep if x["round"] == 15)
    infer = stats(y["inferMs"] for _, y in prep)
    gaps = stats(y["receiptGapMs"] for _, y in prep)
    if infer != raw["inferMs"] or gaps != raw["actionGapMs"]:
        raise ValueError("计时复算与原复盘不一致")
    if len(inputs) != 105 or len(prep) != 96 or sum(y["candidateCount"] for y in labels) != 2918:
        raise ValueError("未匹配 105 条预测的固定基准")
    report = {
        "format": "joint-m06-v1", "games": 1, "identity": dict(zip(("mode", "map", "band"), IDENTITY)),
        "fragments": len(stops), "startRound": raw["startRound"], "attached": raw["attached"],
        "resumes": len(raw["attached"]) - 1, "stops": stops, "readyRounds": raw["ready"],
        "cutoffs": raw["cutoffs"], "outcome": raw["outcome"],
        "visibleLayersAt15": {b["bondId"]: b["layers"] for b in hidden["before"]["bonds"] if b.get("active")},
        "decisions": dict(Counter(x["decision"] for x in inputs)),
        "candidateCount": sum(y["candidateCount"] for y in labels),
        "issued": dict(Counter(y["issued"]["name"] for _, y in prep)),
        "fullBoard": sum(x["before"]["deployCount"] >= x["before"]["deployCap"] for x, _ in prep),
        "court": court_observations(prep),
        "clockOverrides": [{"seq": y["seq"], "round": x["round"], "seconds": x["clockAfterInferenceSec"],
                            "from": y["proposed"]["name"], "to": y["issued"]["name"]} for x, y in prep if y["source"] == "clock"],
        "prepInferMs": infer, "prepReceiptGapMs": gaps,
        "prepStartScanMs": stats(s["scanMs"] for s in scans if s["kind"] == "prep start"),
        "holdingsScanMs": stats(s["scanMs"] for s in scans if s["kind"] == "holdings refresh"),
        "timedPrep": sum(x["clockAfterInferenceSec"] is not None for x, y in prep),
        "nextDecisionGapMs": stats(y["nextDecisionGapMs"] for x, y in prep),
        "crossesReadyFloor": sum(y["crossesReadyFloor"] is True for x, y in prep),
        "scans": scans, "layouts": layouts,
        "notes": [
            "单局离线回放。第 12、13 回合无整备决策，未确认最终结算。六个片段不能随机拆分当成独立对局。",
            "features.jsonl 和 labels.jsonl 按 seq 一对一连接。只用 before 等推理前字段预测，clockAfterInferenceSec 仅供推理后的倒计时保护。空值表示未知。",
            "receiptGapMs 是同一整备内到下一条普通操作回执的间隔，排除就绪和收尾。nextDecisionGapMs 是下一整备决策前倒计时的下降量，包含奖励或复查耗时，二者不能相加。",
            "crossesReadyFloor 表示从普通回合 12 秒或首领回合 26 秒预留线以上跨到线内。记录的指令不等于已验证成功的输入，更不代表最优策略。",
        ],
    }
    return report, inputs, labels


def main():
    report, inputs, labels = compile_match()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, data in (("features", inputs), ("labels", labels)):
        (OUT / (name + ".jsonl")).write_text("".join(json.dumps(r, ensure_ascii=False, allow_nan=False) + "\n" for r in data), encoding="utf8")
    (OUT / "summary.json").write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps({k: report[k] for k in ("decisions", "candidateCount", "timedPrep", "prepInferMs", "prepReceiptGapMs",
                                              "prepStartScanMs", "holdingsScanMs", "nextDecisionGapMs", "crossesReadyFloor")}))


if __name__ == "__main__":
    main()
