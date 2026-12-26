"""Read-only reconstruction of the interrupted R7 reward after a paid merge.

Parse the original native log or its gzip rotations. Keep only the incident,
never the device identifiers, player list or images. No harness or I/O backend.
"""
from datetime import datetime, timezone, timedelta
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "runs/desktop/joint034-live-01-c/live/alpha-ark"
OUT = ROOT / "runs/desktop/assessment045/trace"
ZONE = timezone(timedelta(hours=8))


def _require(condition, label):
    if not condition:
        raise ValueError("Missing or inconsistent R7 evidence: " + label)


def _stamp(t):
    return datetime.fromtimestamp(t, ZONE).isoformat(" ", timespec="milliseconds")[:23]


def _read_window(folder, begin, end, pid):
    """Collect a small chronological slice, maintaining native order within the same ms."""
    lo, hi = _stamp(begin).encode(), _stamp(end).encode()
    token = f"[Px{pid}]".encode()
    for path in sorted([*folder.glob("maafw*.log"), *folder.glob("maafw*.log.gz")]):
        with (gzip.open if path.suffix == ".gz" else open)(path, "rb") as stream:
            for number, raw in enumerate(stream, 1):
                if not lo <= raw[1:24] <= hi:
                    continue
                if b"::run_action]" in raw and b"[result=" in raw:
                    kind, key = "action", b"[result="
                elif b"[msg=Node.PipelineNode." in raw and b".Starting]" not in raw:
                    kind, key = "node", b"[details="
                elif b"[msg=Node.NextList.Failed]" in raw:
                    kind, key = "miss", b"[details="
                elif b"::run_task] task end: " in raw:
                    kind, key = "end", b"[cb_detail="
                elif b"Task timeout [pretask.name=Shop.BuySlot]" in raw:
                    kind, key = "timeout", None
                elif b"save on error to" in raw and b"_Shop.BuySlot.png" in raw:
                    kind, key = "screenshot", None
                else:
                    continue
                _require(token in raw[:55], "process")
                if key:
                    obj = json.loads(raw.split(key, 1)[1].rstrip()[:-1])
                elif kind == "timeout":
                    elapsed, limit = re.findall(rb"=(\d+)ms\]", raw)
                    obj = dict(elapsedMs=int(elapsed), limitMs=int(limit))
                else:
                    obj = {"filename": raw.strip().split(b"/")[-1].decode()}
                yield NS(kind=kind, data=obj, t=raw[1:24].decode(), path=path.name, line=number)


def _one(seq, label):
    found = list(seq)
    _require(len(found) == 1, label)
    return found[0]


def _best(node, name):
    reco = node.data["reco_details"]
    sub = _one((d for d in reco["detail"] if d["name"] == name), name)
    best = sub["detail"]["best"]
    _require(sub["algorithm"] == "Custom" and best in sub["detail"]["filtered"], name + " match")
    return best["detail"]


def _node(row):
    d = row.data
    if d["reason"] == "recognition_timeout":
        _require(d["name"] == "Shop.BuySlot" and not d.get("node_details") and not d.get("action_details"),
                 "empty timeout")
        return dict(name="", completed=False, action=None, success=None, recognition_present=False)
    node, action = d["node_details"], d["action_details"]
    _require(action["name"] == node["name"] and node["node_id"] == d["node_id"]
             and action["action_id"] == node["action_id"] and node["reco_id"] == d["reco_details"]["reco_id"],
             "node/action link")
    return dict(name=node["name"], completed=node["completed"], action=action["action"],
                success=action["success"], recognition_present=True)


def as_job(nodes):
    """Maa-shaped test double of a finished nested task. This cannot send input."""
    return NS(succeeded=True, nodes=[
        NS(name=n["name"], completed=n["completed"], recognition=NS() if n["recognition_present"] else None,
           action=None if n["action"] is None else NS(success=n["success"], action=NS(value=n["action"])))
        for n in nodes])


def _incident(events, paid_row, stop):
    events = sorted(events, key=lambda e:e.t)
    tasks = [e for e in events if e.kind == "end" and e.data["entry"] == "Shop.Buy"]
    _require(len(tasks) == 2 and tasks[0].data["task_id"] != tasks[1].data["task_id"]
             and all(e.data["status"] == 3000 and e.data["reason"] == "completed" for e in tasks), "shop tasks")
    paid, reward = (e.data["task_id"] for e in tasks)
    nodes = [e for e in events if e.kind == "node"]
    actions = [e for e in events if e.kind == "action"]
    by_id = {e.data["action_id"]: e for e in actions}
    _require(len(by_id) == len(actions), "duplicate native action")
    for node in nodes:
        a = node.data.get("action_details")
        if a:
            original = by_id.get(a["action_id"])
            _require(original and original.data == a and original.t <= node.t, "native action")
    linked = [n.data["action_details"]["action_id"] for n in nodes if n.data.get("action_details")]
    _require(len(linked) == len(actions) and set(linked) == set(by_id)
             and all(e.data["action"] in ("DoNothing","StopTask","Click","Custom") for e in actions),
             "unattributed input")
    paid_nodes, reward_nodes = ([n for n in nodes if n.data["task_id"] == task] for task in (paid, reward))
    p, r = [list(map(_node, seq)) for seq in (paid_nodes, reward_nodes)]
    route = ["Shop.Buy","Scene.ShopChoice","Shop.BuySlot"]
    _require([s["name"] for s in p] == route + ["Shop.BuyPopup","Shop.Submitted"], "paid confirmation")
    _require([s["name"] for s in r] == route + ["Scene.ReopenPurchase","__ScenePrivate.Shop.OpenSlot","",
                                               "Shop.ConfirmationUnavailable"], "interrupted reward")
    _require([s["action"] for s in p] == ["DoNothing","DoNothing","Click","Click","DoNothing"]
             and [s["action"] for s in r] == ["DoNothing","DoNothing","Click","DoNothing","Click",None,"StopTask"]
             and all(s["completed"] is True and s["success"] is True for s in p+r if s["name"]), "action sequence")
    selected = _best(reward_nodes[2], "Shop.ExpectedOffer")
    _require(selected == _best(reward_nodes[3],"Shop.ExpectedOffer"), "reopened card")
    purchase, pos = selected["purchase"], selected["position"]
    paid_receipt = paid_row["result"]
    _require(all(type(record[key]) is int for record in (purchase,paid_receipt)
                 for key in ("slot","screenSlot","round","shopLevel","fundsBefore","price")), "numeric fields")
    _require(dict(_best(paid_nodes[2], "Shop.ExpectedOffer")["purchase"], submitted=True) == paid_receipt
             and paid_receipt["price"] > 0 and paid_row["command"] == {"name":"buy","slot":paid_receipt["slot"]},
             "paid transaction")
    merged, observation, visible, encode, submit = [
        _one((n for n in nodes if (n.data.get("node_details") or {}).get("name") == name),name)
        for name in ("Prep.MergeAnimation","Screen.PrepObservation","Reward.Visible","Reward.Encode","Reward.Submit")]
    _require(len({e.data["task_id"] for e in (visible, encode, submit)}) == 1
             and all(_node(e)["success"] is True for e in (merged, observation, visible, encode))
             and _node(submit)["success"] is False and submit.data["reason"] == "action_failed", "reward dispatch")
    _require(tasks[0].t <= _stamp(paid_row["t"]) < merged.t < observation.t <= visible.t <= encode.t
             <= reward_nodes[0].t < reward_nodes[-1].t <= tasks[1].t <= submit.t <= _stamp(stop["t"]), "ordering")
    read = _best(observation,"Screen.Read")
    observed, slot = read["state"], purchase["slot"]
    own = observed["self"]
    shop = own["shop"]
    _require(type(slot) is int and 0 <= slot < len(shop["slots"]) and slot == pos["engineIndex"]
             and pos["screenIndex"] == purchase["screenSlot"] and purchase["kind"] == "chess"
             and purchase["price"] == 0 and shop["rewardPhase"] is True and shop["rewardPending"] is True
             and shop["level"] == purchase["shopLevel"] == paid_receipt["shopLevel"]
             and paid_receipt["fundsBefore"] - paid_receipt["price"] == own["funds"] == purchase["fundsBefore"]
             and observed["match"]["round"] == purchase["round"] == paid_receipt["round"] == paid_row["round"] == 7
             and observed["config"]["modeId"] == paid_row["state"]["config"]["modeId"]
             and observed["match"]["stageId"] == paid_row["state"]["match"]["stageId"], "offer ledger")
    card = shop["slots"][slot]
    _require(card["sold"] is False and all(card[k] == purchase[k] for k in ("id","price","kind")), "reward identity")
    # The observed reward list is compact. AlphaArk's six-slot reward_view
    # retains the original shop index instead of compacting its action space.
    index = _one((i for i,c in enumerate(shop["rewardOffer"]["slots"]) if c == card), "observation index")
    _require(slot < 6 and [i for i,c in enumerate(shop["slots"]) if c.get("id") == card["id"]] == [slot],
             "AlphaArk reward slot")
    _require(stop["error"] == f"Purchase confirmation did not open for engine slot {slot}; no confirmation sent",
             "stop message")
    clicks = [e for e in actions if e.t >= paid_nodes[0].t and e.data["action"] == "Click"]
    _require([c.data for c in clicks] == [n.data["action_details"] for n in
              (paid_nodes[2],paid_nodes[3],reward_nodes[2],reward_nodes[4])]
             and all(c.data["detail"]["point"] == pos["center"] for c in clicks[2:]), "click history")
    gap = datetime.fromisoformat(clicks[3].t) - datetime.fromisoformat(clicks[2].t)
    _require(gap > timedelta(0), "repeat chronology")
    failed = [e for e in events if e.kind == "miss" and e.data["task_id"] == reward]
    _require(failed and [e.data["round"] for e in failed] == list(range(1,len(failed)+1))
             and all(e.data["reason"] == "no_candidate_selected" and e.data["name"] == "Shop.BuySlot"
                     and [n["name"] for n in e.data["list"]] == ["Shop.BuyPopup","Scene.ReopenPurchase"]
                     and reward_nodes[4].t <= e.t <= reward_nodes[5].t for e in failed), "failed recognition")
    timeout = _one((e for e in events if e.kind == "timeout"), "timeout")
    image = _one((e for e in events if e.kind == "screenshot"), "screenshot")
    _require(timeout.t == reward_nodes[5].t and timeout.data["elapsedMs"] >= timeout.data["limitMs"]
             and timeout.t <= image.t <= tasks[1].t and stop["screenshot"] == "maa/on_error/" + image.data["filename"],
             "screenshot sequence")
    def point(e):
        return dict(time=e.t, log=e.path, line=e.line, action=e.data["name"], point=e.data["detail"].get("point"))
    return dict(offline=True, deviceInputs=0, paid=paid_receipt, paidClicks=[point(e) for e in clicks[:2]],
                observed=observed, shopEvidence=read["shopEvidence"], selected=purchase, position=pos,
                command=dict(name="reward",slot=slot), commandSource="inferredFromAlphaArkRewardSlot",
                observedRewardIndex=index,
                taskId=reward, nodes=r, rewardClicks=[point(e) for e in clicks[2:]], failedLists=len(failed),
                repeatGapMs=round(gap.total_seconds()*1000), taskCompleted=True, rewardSubmitSucceeded=False,
                timeout=timeout.data, timedOutAt=timeout.t, submitted=False, serverAward=None,
                rewardSubmit=point(by_id[submit.data["action_details"]["action_id"]]), screenshot=stop["screenshot"],
                paidDecisionLeftSec=paid_row["timeLeftSec"], stopAt=_stamp(stop["t"]))


def trace(base=BASE):
    base = Path(base)
    raw = (base/"game00/decisions.jsonl").read_bytes()
    move, paid, stop = [json.loads(line) for line in raw.splitlines() if line.strip()][-3:]
    folder = base.parent.parent
    status = json.loads((folder/"status.json").read_text(encoding="utf-8-sig"))
    _require(status["device"] == "adb" and status["mode"] == "joint" and status["state"] == "error"
             and status["model"] == "AlphaArk 0.3.0"
             and status["round"] == paid["round"] and status["message"] == stop["error"]
             and move["command"]["name"] == "move" and paid["decision"] == "prep" and stop["decision"] == "stop"
             and all(r["mode"] == "auto" for r in (move,paid,stop)) and move["t"] < paid["t"] < stop["t"],
             "session")
    result = _incident(_read_window(base/"maa",move["t"],stop["t"],status["pid"]),paid,stop)
    result.update(logHash=sha256(raw).hexdigest(),
                  screenshotHash=sha256((base/result["screenshot"]).read_bytes()).hexdigest())
    return result


def followup(report):
    """Later rounds independently read the hand. They cannot prove acquisition time."""
    found = []
    for rnd, suffix in [(8,"d"),(9,"e"),(10,"g")]:
        folder = BASE.parents[2] / ("joint034-live-01-"+suffix)
        base = folder/"live/alpha-ark"
        status = json.loads((folder/"status.json").read_text(encoding="utf-8-sig"))
        raw = (base/"game00/decisions.jsonl").read_bytes()
        attached, calibration = [json.loads(line) for line in raw.splitlines() if line.strip()][:2]
        stage = report["observed"]["match"]["stageId"]
        _require(status["device"] == "adb" and status["mode"] == "joint" and status["session"] == folder.name
                 and attached["decision"] == "match attached" and attached["result"]["stage"] == stage
                 and attached["result"]["mode"] == report["observed"]["config"]["modeId"]
                 and attached["round"] == calibration["round"] == rnd and calibration["decision"] == "calibration"
                 and report["stopAt"] < _stamp(attached["t"]), "follow-up round")
        result = calibration["result"]
        card = _one((c for c in result["hand"] if c.get("id") == report["selected"]["id"]), "post-stop card")
        events = list(_read_window(base/"maa", attached["t"], calibration["t"], status["pid"]))
        nodes = [e for e in events if e.kind == "node" and e.data.get("node_details")]
        def hit(n):
            return n.data["reco_details"]["detail"]["best"]["detail"]
        read = _one((n for n in nodes if n.data["node_details"]["name"] == "Hand.ReadDetails"
                     and hit(n).get("id") == card["id"]), "hand read")
        pick = _one((n for n in nodes if n.data["node_details"]["name"] == "Hand.Pick"
                     and n.data["task_id"] == read.data["task_id"]), "hand target")
        _require(pick.t < read.t and hit(pick)["round"] == rnd and hit(pick)["stageId"] == stage
                 and all(_node(e)["success"] is True for e in (pick,read))
                 and hit(read)["candidateIds"] == [card["id"]] and hit(read)["status"] == "occupied"
                 and card == dict(hit(read), source="details", screenSlot=card["screenSlot"]), "hand identity")
        found.append(dict(round=rnd,session=folder.name,logHash=sha256(raw).hexdigest(),card=card,
                          pick=pick.t,point=pick.data["action_details"]["detail"]["point"],read=read.t,
                          nativeLine=read.line,remaining=hit(pick)["remaining"],calibrationApplied=result["applied"],
                          issues=result["issues"]))
    return dict(offline=True, deviceInputs=0, sameRoundReceipt=False, acquisitionProven=False, laterReads=found)


if __name__ == "__main__":
    report = trace()
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/"incident.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    (OUT/"followup.json").write_text(json.dumps(followup(report),indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    print(report["selected"],report["rewardClicks"])
