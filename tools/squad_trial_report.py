"""Summarize recorded decisions and controller costs. Offline, never contacts a device."""
import argparse
from collections import Counter, defaultdict
import csv
import json
import math
import statistics
from pathlib import Path


def quantiles(data):
    data = sorted(v for v in data if v is not None)
    if not data:
        return {"n": 0}
    return dict(n=len(data), mean=round(statistics.mean(data), 2), median=round(statistics.median(data), 2),
                p95=round(data[math.ceil(.95 * len(data)) - 1], 2), maximum=round(data[-1], 2))


def perf(path):
    if not path.exists():
        return {}
    samples = defaultdict(lambda: defaultdict(Counter))
    with path.open(encoding="utf-8-sig") as f:
        for x in csv.DictReader(f):
            if not x.get("wsMiB"):
                continue
            for group in (x["group"], "controller" if x["group"] != "mumu" else None):
                if group:
                    row = samples[group][x["time"]]
                    row["cpu"] += float(x["cpu"])
                    row["wsMiB"] += float(x["wsMiB"])
    return {group: {k: quantiles(row[k] for row in times.values()) for k in ("cpu", "wsMiB")}
            for group, times in samples.items()}


def read(path):
    with path.open(encoding="utf-8-sig") as f:
        return [json.loads(x) for x in f if x.strip()]


def obj(value):
    return value if isinstance(value, dict) else {}


def receipt_matches(cmd, event):
    """The engine's receipt is separate from a proposal and from visual confirmation."""
    result = obj(event.get("result"))
    rnd = event["round"]
    if cmd["name"] in ("buy", "reward"):
        receipt = obj(result.get("receipt", result))
        shop = event.get("state", {}).get("self", {}).get("shop", {})
        slots = obj(shop.get("rewardOffer") if cmd["name"] == "reward" else shop).get("slots") or []
        i = cmd.get("slot")
        if type(i) is not int or not 0 <= i < len(slots) or not slots[i]:
            return False
        return (receipt.get("submitted") is True and receipt.get("round") == rnd
                and not receipt.get("alreadyTracked") and receipt.get("slot") == i
                and slots[i]["id"] == receipt.get("id") and receipt.get("price") == slots[i]["price"])
    if cmd["name"] == "refresh":
        return (result.get("clicked") is True and result.get("action") == "refresh"
                and obj(result.get("after")).get("round") == rnd)
    if cmd["name"] == "equip":
        return (result.get("item") == cmd["itemUid"] and result.get("target") == cmd["targetUid"]
                and (result.get("consumed") is True or result.get("attachmentVerified") is True))
    if cmd["name"] == "end":
        return result.get("ready") == dict(submitted=True, startedRound=rnd)
    return False


def summary(directory):
    status = json.loads((directory / "status.json").read_text(encoding="utf-8"))
    records = read(directory / "trial.jsonl")
    events = read(directory / "live/alpha-ark/game00/decisions.jsonl")
    actions = [x for x in records if x.get("reply", {}).get("phase") in ("econ", "offer")]
    replies = [x["reply"] for x in records if "reply" in x]
    predicted = [x["reply"]["baseline"] for x in actions if x["reply"]["baseline"]]
    result = {x["commandId"]: x for x in events if x.get("commandId") and "result" in x}
    steps = [x for x in records if "adopted" in x]
    matched = []
    submitted = []
    for step in steps:
        event = result.get(step["commandId"])
        if (event and event.get("decisionSource") == "squad-10" and event.get("command") == step["adopted"]
                and event.get("round") == step["round"]):
            matched.append(step["commandId"])
            if receipt_matches(step["adopted"], event):
                submitted.append(step["commandId"])
    layouts = [x["layoutReceipt"] for x in records if "layoutReceipt" in x]
    rounds = {}
    for x in records:
        reply = x.get("reply", {})
        rnd = reply.get("round")
        if not rnd:
            continue
        state = x["request"]["state"]["self"]
        row = rounds.setdefault(rnd, dict(lp=state.get("lp"), phases=Counter(), blocked=Counter(), taken=0))
        row["phases"][reply["phase"]] += 1
        row["blocked"].update(reply["blocked"])
        row["taken"] += int(reply["take"])
        if reply.get("layout"):
            row.update(layout=reply["layout"], field=[p["id"] for p in state["board"] if p])
            row["active"] = {b["bondId"]: b.get("layers") for b in state["bonds"] if b.get("active")}
        row.update(level=state["shop"]["level"], funds=state["funds"])
    for x in events:
        if x["decision"] == "starting battle":
            rounds.setdefault(x["round"], {})["prepMs"] = x.get("result", {}).get("activePrepMs")
        if obj(obj(x.get("result")).get("ready")).get("submitted"):
            rounds.setdefault(x["round"], {})["ready"] = x["result"]["ready"].get("startedRound") == x["round"]
    return dict(session=status["session"], state=status["state"], outcome=status.get("outcome"),
                passedRounds=status.get("passedRounds"), decisions=Counter(x["decision"] for x in events),
                attachToLastEventSec=round(events[-1]["t"] - events[0]["t"], 1) if events else None,
                modelSha256=sorted(set(x["modelSha256"] for x in replies)),
                training=sorted(set(x["trainedMode"] for x in replies)),
                observed=sorted(set(x["mode"] for x in replies)),
                comparison=dict(total=len(actions), predicted=len(predicted), alpha=sum(p["matched"] for p in predicted),
                                desktop=sum(p["desktopMatched"] for p in predicted),
                                missingEventIds=[x["request"]["commandId"] for x in actions if
                                                 x["request"].get("commandId") not in result]),
                scored=[x["first"] for x in replies if x["scored"]], proposed=sum(x["take"] for x in replies),
                adopted=len(steps), matchingEvents=matched, matchingReceipts=submitted,
                layoutExecuted=sum(x.get("executed", False) for x in layouts),
                layoutVerified=sum(x.get("visualConfirmed", False) for x in layouts),
                disabled=[x["disabled"] for x in records if "disabled" in x],
                blocks=Counter(k for x in replies for k in x["blocked"]),
                latencyMs=dict(alpha=quantiles(x.get("inferMs") for x in events if "squadTrial" in x),
                               review=quantiles(x["elapsedMs"] for x in actions if x["reply"]["baseline"]),
                               scoring=quantiles(x.get("scoreMs") for x in replies),
                               layoutReview=quantiles(x["elapsedMs"] for x in records if
                                                      x.get("reply", {}).get("phase") == "layout"),
                               prep=quantiles(x.get("prepMs") for x in rounds.values()),
                               holdings=quantiles(obj(x.get("result")).get("scanMs") for x in events
                                                  if x["decision"] == "holdings refresh")),
                samples=perf(directory / "perf.csv"), rounds=rounds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    data = summary(args.directory)
    print(json.dumps(data, ensure_ascii=False, indent=2))
