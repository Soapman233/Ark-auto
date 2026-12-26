"""Read-only timing analysis for two historical joint archives.

This command reads stored decision rows and MaaFramework *run_action* results.
It cannot communicate with a device or verify a server-side result.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import gzip
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import statistics

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs/desktop"
HARNESS = ROOT / ".runtime/ark-full/ArkHarness"
OUTPUT = RUNS / "assessment043/latency"
ZONE = timezone(timedelta(hours=8))
READY = ("Battle.ReadyBattle", "Battle.ReadyOnce", "Battle.ClickReady",
         "Battle.ConfirmReady", "Battle.ReadySubmitted")
SCAN = ("Holdings.Field", "Holdings.Board", "Holdings.Row", "Holdings.Hand",
        "Holdings.Rack", "Holdings.Items", "BoardRead.Pick", "BoardRead.ReadDetails", "BoardRead.Empty")
NAMES = frozenset(READY + SCAN)
ACTIONS = frozenset(("buy", "sell", "level", "refresh", "move", "equip", "freeze", "end", "ready"))
DEVICES = {"pc": "LongPressKey", "mumu": "Click"}


def number(v):
    return type(v) in (float, int) and math.isfinite(v)


def positive(v):
    return type(v) is int and v > 0


def milliseconds(a, b):
    return round((b-a)*1000)


def stats_ms(seq):
    numbers = sorted(seq)
    if not numbers:
        return {"n": 0}
    return dict(n=len(numbers), medianMs=round(statistics.median(numbers), 3),
                p95Ms=numbers[math.ceil(.95*len(numbers))-1], maxMs=numbers[-1])


@dataclass(frozen=True, order=True)
class Event:
    t: float
    pid: int
    name: str
    op: str
    ok: bool


def native_events(folder):
    # Both archives record local UTC+8 timestamps, including across log rotation.
    paths = sorted([*folder.glob("maafw*.log"), *folder.glob("maafw*.log.gz")])
    events = []
    for path in paths:
        with (gzip.open if path.suffix == ".gz" else open)(path, "rb") as stream:
            for line in stream:
                if b"::run_action]" not in line or b"[result=" not in line or b'"action":' not in line:
                    continue
                meta = json.loads(line.split(b"[result=", 1)[1].rstrip()[:-1])
                if meta["name"] not in NAMES:
                    continue
                match = re.search(rb"\[Px([0-9]+)\]", line)
                if not match:
                    raise ValueError("Missing native process identifier")
                date = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=ZONE)
                events.append(Event(date.timestamp(), int(match[1]), meta["name"],
                                    meta["action"], meta["success"] is True))
    if not events:
        raise ValueError("No native events")
    return sorted(events)


def archive(device, root, number, native, pid=None):
    name = f"game{number:02d}"
    raw = (root / name / "decisions.jsonl").read_bytes()
    records = [json.loads(line) for line in raw.decode("utf-8-sig").splitlines() if line]
    if not records or not all(number_ok(r.get("t")) and r.get("mode") == "auto" for r in records):
        raise ValueError("Missing or invalid action log")
    if any(a["t"] > b["t"] for a, b in zip(records, records[1:])):
        raise ValueError("Decision timestamps are not monotonic")
    tx = [e for e in native if records[0]["t"] <= e.t <= records[-1]["t"]]
    processes = {e.pid for e in tx}
    if len(processes) != 1 or (pid is not None and processes != {pid}):
        raise ValueError("No unique clock/process match")
    if any(e.name == READY[2] and e.op != DEVICES[device] for e in tx):
        raise ValueError("Unexpected device action")
    return dict(device=device, logHash=sha256(raw).hexdigest(), records=records, events=tx)


def number_ok(value):
    return number(value) and value > 0


def archives():
    for tag, idx in (("b", 1), ("c", 0)):
        folder = RUNS / ("joint034-live-01-" + tag)
        status = json.loads((folder / "status.json").read_text("utf-8-sig"))
        if status["device"] != "adb" or not positive(status["pid"]):
            raise ValueError("No archived MuMu process")
        root = folder / "live/alpha-ark"
        yield "mumu-"+tag, archive("mumu", root, idx, native_events(root / "maa"), status["pid"])
    root = HARNESS / "logs/live/alpha-ark"
    native = native_events(root / "maa")
    for idx in (0, 2, 3, 4, 5):
        yield f"pc-{idx:02d}", archive("pc", root, idx, native)


def unique_span(events, first, last):
    start = [e for e in events if e.name == first]
    end = [e for e in events if e.name == last]
    if not end:
        return None
    if (len(start) != 1 or len(end) != 1 or not start[0].ok or not end[0].ok
            or start[0].t > end[0].t):
        raise ValueError("Ambiguous native timing")
    return milliseconds(start[0].t, end[0].t)


def scan_window(row, events):
    result = row["result"]
    total, scan, preview = (result[k] for k in ("prepMs", "scanMs", "previewMs"))
    if not all(positive(ms) for ms in (total, scan, preview)) or total < scan + preview:
        raise ValueError("Malformed preparation timing")
    tx = [e for e in events if row["t"]-total/1000 <= e.t <= row["t"]]
    board = unique_span(tx, "Holdings.Field", "Holdings.Board")
    hand = unique_span(tx, "Holdings.Row", "Holdings.Hand")
    rack = unique_span(tx, "Holdings.Rack", "Holdings.Items")
    parts = sum(ms or 0 for ms in [board, hand, rack])
    if parts > scan+3:
        raise ValueError("Subtasks exceed scan")
    clicks = [e for e in tx if e.name.startswith("BoardRead.")]
    if (len(clicks) % 2 or any(not e.ok for e in clicks)
            or any((a.name,a.op) != ("BoardRead.Pick","Click") or (b.name,b.op) not in (
                    ("BoardRead.ReadDetails","Click"),("BoardRead.Empty","DoNothing"))
                   for a,b in zip(clicks[::2],clicks[1::2]))):
        raise ValueError("Incomplete board inspections")
    empty = sum(e.name == "BoardRead.Empty" for e in clicks)
    return dict(prepMs=total, previewMs=preview, scanMs=scan, boardMs=board, handMs=hand, rackMs=rack,
                details=len(clicks)//2 - empty, emptyReads=empty, fieldIdentities=result.get("fieldIdentities"),
                handFromShop="hand" in (result.get("shopFrameAreas") or ()))


def ready_window(rows, events, device, floor):
    tx = [e for e in events if e.name in READY]
    starts = [r for r in rows if r["decision"] in ("starting battle", "ready unverified", "prep cutoff")]
    if not starts and not tx:
        return {"status": "noAttempt"}
    if len(starts) == 1 and starts[0]["decision"] == "prep cutoff" and not tx:
        return {"status": "cutoff"}
    if len(starts) != 1 or any(not e.ok for e in tx) or len({e.pid for e in tx}) != 1:
        return {"status": "unmatched"}
    marker = starts[0]
    confirm = any(e.name == READY[3] for e in tx)
    order = list(READY) if confirm else [*READY[:3], READY[-1]]
    if ([e.name for e in tx] != order or tx[2].op != DEVICES[device]
            or (confirm and tx[3].op != "Click")
            or any(a.t > b.t for a,b in zip(tx,tx[1:]))
            or not 0 <= marker["t"]-tx[-1].t < .5):
        return {"status": "unmatched"}
    elapsed = milliseconds(tx[0].t, marker["t"])
    result = dict(status="unverified", confirm=confirm, nativeElapsedMs=elapsed,
                  beforeInputMs=milliseconds(tx[0].t, tx[2].t),
                  afterInputMs=milliseconds(tx[2].t, tx[-1].t),
                  reserveMinusNativeMs=floor*1000-elapsed)
    # A native terminal alone is not evidence of a same-round submission.
    if marker["decision"] != "starting battle":
        return result
    candidates = [row for row in rows if row["decision"] == "prep"
                  and row["command"]["name"] in ("ready", "end")]
    if len(candidates) != 1:
        return result
    end = candidates[0]
    receipt = end.get("result") or {}
    if end["command"]["name"] == "end":
        receipt = receipt.get("ready") or {}
    rnd = marker["round"]
    if (not positive(rnd) or rnd != end["round"] or not positive(receipt.get("startedRound"))
            or rnd != receipt["startedRound"] or receipt.get("submitted") is not True
            or not 0 <= end["t"]-marker["t"] < .5):
        return result
    timing = marker.get("readyTiming")
    if timing is not None:
        before, ms = timing.get("beforeSec"), timing.get("elapsedMs")
        if not number_ok(before) or not positive(ms) or abs(ms-elapsed) > 100:
            return result
        result.update(clientMs=ms, clientBeforeMs=round(before*1000), clientAfterMs=round(before*1000)-ms)
    result["status"] = "loggedSubmission"
    return result


def decision_intervals(rows, floor):
    """Differences between consecutive readings include rescan/reward and any timer correction."""
    last = None
    awards = False
    reread = 0
    intervals, near, costs = [], [], []
    for row in rows:
        kind = row["decision"]
        # ArkHarness appends 'starting battle' *before* the completed prep
        # command holding the time at which Ready or END was selected.
        if kind in ("ready unverified", "prep cutoff", "stop"):
            last = None
        if kind in ("recruitment reward", "equipment reward"):
            awards = True
        if kind == "holdings refresh":
            reread += row["result"]["scanMs"]
        if kind != "prep":
            continue
        name = row["command"]["name"]
        if name not in ACTIONS:
            raise ValueError("Unknown action")
        ms = row.get("inferMs")
        if number(ms) and ms >= 0:
            costs.append(ms)
        left = row.get("timeLeftSec")
        if not number(left):
            last = None
            continue
        now = round(left*1000)
        if now <= floor*1000:
            near.append(dict(action=name, beforeMs=now))
        if last is not None:
            prior, start, area = last
            if start >= now:
                intervals.append(dict(action=prior, ms=start-now, awards=awards, area=area,
                                      rereadMs=reread, beforeMs=start, afterMs=now))
        area = None
        if name in ("move", "equip", "sell"):
            uid = row["command"].get("itemUid" if name=="equip" else "uid")
            own = row["state"]["self"]
            found = [k for k in ("hand","board","temp") for p in own[k] if p and p["uid"] == uid]
            if len(found) == 1:
                area = found[0]
        last = None if name in ("ready", "end") else (name, now, area)
        awards = False
        reread = 0
    return intervals, near, costs


def sections(records):
    anchors = [i for i,r in enumerate(records) if r["decision"] == "prep start"]
    for i, start in enumerate(anchors):
        stop = anchors[i+1] if i+1 < len(anchors) else len(records)
        rnd = records[start]["round"]
        if not positive(rnd) or rnd > 15:
            raise ValueError("Unknown joint round")
        frame = records[start:stop]
        rows = [r for r in frame if r.get("round") == rnd]
        if not rows or not any(r["decision"] == "prep" for r in rows):
            raise ValueError("Missing commands")
        yield rnd, rows, frame[-1]["t"]


def analyze(records, events, device):
    seen = set()
    for rnd, rows, until in sections(records):
        if rnd in seen:
            raise ValueError("Repeated start, review manually")
        seen.add(rnd)
        floor = 26 if rnd in (14, 15) else 12
        for r in rows:
            if r["decision"] == "prep" and (
                    r["state"]["config"]["modeId"] not in ("mode_multi_funny", "mode_multi_abyss")
                    or r["state"]["match"]["round"] != rnd):
                raise ValueError("Mismatching joint observation")
        scan = scan_window(rows[0],events)
        tx = [e for e in events if rows[0]["t"] <= e.t <= until]
        ready = ready_window(rows,tx,device,floor)
        intervals, near, costs = decision_intervals(rows, floor)
        rereads = [r["result"]["scanMs"] for r in rows if r["decision"] == "holdings refresh"]
        yield dict(round=rnd, floorSec=floor, scan=scan, rereadsMs=rereads, ready=ready,
                   atOrBelowFloor=near, decisionIntervals=intervals, inferMs=costs)


def group(rounds):
    ready = [r["ready"] for r in rounds]
    submits = [r for r in ready if r["status"] == "loggedSubmission"]
    buckets = defaultdict(list)
    for r in rounds:
        for interval in r["decisionIntervals"]:
            buckets[interval["action"] + ("+reward" if interval["awards"] else "")].append(interval["ms"])
    sales = [s for r in rounds for s in r["decisionIntervals"] if s["action"]=="sell" and not s["awards"]]
    return dict(rounds=len(rounds), counts=dict(Counter(item["status"] for item in ready)),
                readyNative=stats_ms(item["nativeElapsedMs"] for item in submits),
                readyTimed=stats_ms(item["clientMs"] for item in submits if "clientMs" in item),
                prep=stats_ms(r["scan"]["prepMs"] for r in rounds),
                openingScan=stats_ms(r["scan"]["scanMs"] for r in rounds),
                subsequentScan=stats_ms(ms for r in rounds for ms in r["rereadsMs"]),
                decisionIntervals={k:stats_ms(bucket) for k,bucket in sorted(buckets.items())},
                salesByArea={key:stats_ms(s["ms"] for s in sales if s["area"]==key) for key in ("hand","board")},
                salesAboveCold6200=sum(s["ms"]>6200 for s in sales),
                infer=stats_ms(ms for r in rounds for ms in r["inferMs"]),
                floorReadings=sum(len(r["atOrBelowFloor"]) for r in rounds))


def report():
    sessions = {}
    for label, sample in archives():
        rounds = list(analyze(sample["records"], sample["events"], sample["device"]))
        sessions[label] = dict(device=sample["device"], logHash=sample["logHash"], rounds=rounds)
    grouped = {device:group([r for s in sessions.values() if s["device"] == device for r in s["rounds"]])
               for device in DEVICES}
    return dict(offline=True, deviceInputs=0, sessions=sessions, grouped=grouped,
                notes=["Two historical matches split into process segments. No independent trials or v042 live evidence.",
                       "Only archives with preparation decisions are included. No non-action starts enter the denominator.",
                       "Native elapsed starts at ReadyBattle and ends at the logged outcome. A terminal may be unverified.",
                       "Logged submissions pair the native event sequence with the archived same-round command result.",
                       "Only clientBeforeMs and clientAfterMs measure local timing. No server confirmation is implied.",
                       "reserveMinusNativeMs is a hypothetical budget using present 12/26 floors, not the actual margin.",
                       "Decision intervals cover adjacent countdown samples only. Gaps include actions, reads and clock corrections.",
                       "An at-or-below-floor reading is not itself a timeout. Boss rounds have no successful Ready sample."])


if __name__ == "__main__":
    data = report()
    OUTPUT.mkdir(parents=True,exist_ok=True)
    (OUTPUT / "latency.json").write_text(json.dumps(data,indent=2)+"\n",encoding="utf8")
    print(json.dumps(data["grouped"],indent=2))
