"""Cross-check PC six-card decisions against Maa task lifecycles and actual input."""
from collections import defaultdict
from datetime import datetime
import json
from math import isfinite

from desktop_supply_audit import supply_errors
from desktop_supply_clock import READ, PICK, CONFIRM


_ORDER = ("Desktop.SupplyWait", READ, "Desktop.SupplySubmit", PICK, CONFIRM, "Draft.Submitted")
SUPPLY_NODES = frozenset(_ORDER[:-1])
_TERMINAL = _ORDER[-1]


def _positive(n):
    return type(n) is int and n > 0


def _timestamp(t):
    return type(t) in (int, float) and isfinite(t) and t > 0


def collect_supply(native, line, zone, errors):
    """Parse a PID-filtered log line. The terminal also belongs to other drafts."""
    if b"Desktop.Supply" not in line and b"Draft.Submitted" not in line:
        return
    try:
        if b"[msg=Node.Action.Starting]" in line:
            node = json.loads(line.split(b"[details=", 1)[1].rstrip()[:-1])
            node["_life"] = "start"
        elif b"PipelineTask node done [result=" in line:
            raw, rest = line.split(b"[result=", 1)[1].rsplit(b"] [task_id_=", 1)
            node = json.loads(raw)
            node.update(_life="done", task_id=int(rest.split(b"]", 1)[0]))
        elif b"::run_action]" in line and b"[result=" in line:
            node = json.loads(line.split(b"[result=", 1)[1].rstrip()[:-1])
            node["_life"] = "action"
        else:
            return
        if node["name"] not in _ORDER:
            return
        if not _positive(node["action_id"]):
            raise ValueError("Missing supply action id")
        when = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone).timestamp()
        native.append((when, node))
    except (KeyError, IndexError, TypeError, AttributeError, ValueError, UnicodeError, OverflowError):
        # An absent or incomplete terminal is caught when joining the task.
        if b"Desktop.Supply" in line:
            errors.add("supplyChain")


def _steps(native):
    """Join start, run_action and completion by action, recognition and node IDs."""
    by_id, keep, owners = defaultdict(dict), set(), set()
    for when, event in native:
        if event["name"] not in _ORDER:
            continue
        key, life = event["action_id"], event["_life"]
        if not _positive(key) or not _timestamp(when):
            raise ValueError("Invalid supply event")
        if event["name"] in SUPPLY_NODES:
            keep.add(key)
            if life != "action":
                owners.add(event["task_id"])
        by_id[key].setdefault(life, []).append((when, event))
    # Do not count a bounty or tactic's identically named terminal.
    for key, events in by_id.items():
        if any(e["task_id"] in owners for kind in ("start","done") for _,e in events.get(kind, ())):
            keep.add(key)
    last = 0
    used = set()
    for key in sorted(keep):
        events = by_id[key]
        (start, info), = events["start"]
        (at, action), = events["action"]
        (end, done), = events["done"]
        parent = info["parent"]
        task, node, reco = info["task_id"], done["node_id"], info["reco_id"]
        if (len(events) != 3 or not last <= start <= at <= end
                or not info["name"] == action["name"] == done["name"]
                or not all(_positive(i) for i in (task, done["task_id"], node, reco, done["reco_id"], parent["id"]))
                or task != done["task_id"] or done["reco_id"] != reco
                or parent["kind"] != "node" or parent["id"] != node
                or done["completed"] is not True or action["success"] is not True
                or node in used):
            raise ValueError("Ambiguous native supply lifecycle")
        used.add(node)
        last = end
        yield (task, start, at, end, action)


def _inside(action, recorded, slot, confirm):
    box, detail = action["box"], action["detail"]
    point = detail["point"]
    if (not isinstance(box, list) or len(box) != 4 or not isinstance(recorded, list) or recorded != box
            or not isinstance(point, list) or len(point) != 2
            or not all(type(i) is int for i in box + recorded + point)):
        return False
    x, y, w, h = box
    if not x <= point[0] < x+w or not y <= point[1] < y+h:
        return False
    a, b = 220 + 308 * (slot%3), 120 + 267 * (slot//3)
    if confirm:
        return (action["action"] == "LongPress" and type(detail["duration"]) is int and detail["duration"] == 200
                and 68 <= w <= 170 and 18 <= h <= 53 and abs(x+w/2-a-129) <= 25
                and a+20 <= x and x+w <= a+238 and b+169 <= y and y+h <= b+266)
    return (action["action"] == "Click" and a+96 <= x and x+w <= a+253
            and b+34 <= y and y+h <= b+71)


def valid_supply(rows, native, device, mode):
    """Require two distinct tasks, one physical input per step and a rack receipt."""
    try:
        if supply_errors(rows, device, mode):
            return False
        drafts = [(i, r) for i, r in enumerate(rows) if r.get("decision") == "supply draft"
                  and "supplyTiming" in (r.get("result") or {})]
        steps = list(_steps(native))
        if len(steps) != 6*len(drafts):
            return False
        tasks = set()
        for n, (i, draft) in enumerate(drafts):
            batch = steps[6*n:6*n+6]
            wait, read, submit, pick, confirm, terminal = batch
            if ([s[4]["name"] for s in batch] != list(_ORDER)
                    or [s[0] for s in batch] != [wait[0]]*2+[submit[0]]*4
                    or wait[0] == submit[0] or tasks.intersection((wait[0],submit[0]))
                    or any(s[4]["action"] != "DoNothing" for s in (wait,read,submit,terminal))):
                return False
            tasks.update((wait[0], submit[0]))
            result, rnd = draft["result"], draft["round"]
            slot, checks = result["slot"], result["supplyTiming"]["checks"]
            if (not _inside(pick[4], result["pickBox"], slot, False)
                    or not _inside(confirm[4], result["confirmBox"], slot, True)):
                return False
            # Clock checks finish immediately before Node.Action.Starting.
            # run_action is later, especially for the 200 ms long press.
            before, = [r["t"] for r in rows[:i] if r.get("decision") == "starting battle"
                       and r.get("round") == rnd-1]
            after, = [r["t"] for r in rows[i+1:] if r.get("decision") == "starting battle"
                      and r.get("round") == rnd]
            if (not all(_timestamp(v) for v in (before, draft["t"], after))
                    or not before < wait[1] <= read[1] < pick[1] < confirm[1] < draft["t"] < after
                    or terminal[3] > draft["t"] + .003
                    or confirm[2]-confirm[1] < .18 or pick[3]-pick[2] < .30 or confirm[3]-confirm[2] < .22
                    or any(abs((s[1]-read[1])*1000-(c["checkedMs"]-checks[0]["checkedMs"])) > 250
                           or (confirm[2]-s[1])*1000 >= c["leftMs"] for s,c in zip((read,pick,confirm),checks))):
                return False
        return True
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError):
        return False
