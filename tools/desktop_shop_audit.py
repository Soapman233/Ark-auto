"""Offline evidence checks for joint-mode shop recovery (client >= 0.4.5).

A selection is never a purchase receipt. Match the nested Shop.Buy failure
to one failed outer route, then verify the actual next route or Ready input.
"""
from datetime import datetime
from functools import lru_cache
import gzip
import json
from math import isfinite
from pathlib import Path
import zlib

from desktop_clock import PrepClock
from desktop_core_guard import _ready_proof
from desktop_joint import scan_window

_SHOP = {"shop_preflight", "shop_confirmation"}
_REASONS = _SHOP | {"picker_missing", "rank_unverified", "layout_picker_missing", "hand_sale_mismatch",
                    "deployment_not_sent"}
_AREAS = {"board":"Holdings.Board", "hand":"Holdings.Hand", "temp":"Holdings.Items"}
_ENTRY = {"match start","match attached"}
_ACTION = {"prep", "prep recovery", "recruitment reward", "holdings refresh", "prep start"}
_PURCHASE = {"Shop.Buy", "Scene.ShopChoice", "Shop.BuySlot", "Shop.BuyPopup", "Shop.Submitted",
             "Scene.ReopenPurchase", "Scene.ConfirmPurchase", "__ScenePrivate.Shop.OpenSlot",
             "Shop.ConfirmationUnavailable", "Desktop.ShopBlocked", "Desktop.OperatorFull", "Observe.UnexpectedScreen",
             "Reward.Submit", "Prep.Buy", "Desktop.BuyWindowClosed", "Desktop.OperatorNameUnverified"}
_ROUTE = ("Live.Step", "Live.Snapshot", "Prep.Entry", "Prep.Read", "Prep.State")
_TRACK = _PURCHASE | set(_ROUTE) | set(_AREAS.values()) | {
    "Prep.Dispatch", "Prep.Decide", "Reward.Encode", "Holdings.Start", "Holdings.Done", "Battle.ClickReady"}
_BAD = (AttributeError, IndexError, KeyError, TypeError, ValueError, OverflowError)


def _int(v):
    return type(v) is int and v >= 0


def _time(v):
    return type(v) in (int, float) and isfinite(v) and v > 0


@lru_cache(maxsize=1)
def _slots():
    data = Path(__file__).resolve().parents[1] / ".runtime/ark-full/ArkHarness/calib/slots.json"
    return json.loads(data.read_bytes())["shop"]


def _placement(card):
    data = _slots()
    key = str(card["shopLevel"])
    layout = data["layouts"][data.get("layoutAliases", {}).get(key, key)]
    return next((p for p in layout if p["engineIndex"] == card["slot"]
                 and p["screenIndex"] == card["screenSlot"] and p["kind"] == card["kind"]), None)


def _board(board, rnd, funds):
    return (board["canReady"] is True and _int(board["round"]) and board["round"] == rnd
            and all(_int(board[k]) for k in ("deployed", "cap", "funds", "lp"))
            and 0 < board["deployed"] <= board["cap"] <= 12 and board["lp"] > 0
            and board["funds"] == funds and board["modeId"].startswith("mode_multi_")
            and all(isinstance(board[k], str) and board[k] for k in ("stageId","bandId")))


def _confirmation(row, clock, device, intro):
    rnd, result = row["round"], row["result"]
    card, command = result["selected"], result["command"]
    policy, reward = command["slot"], command["name"] == "reward"
    if (result["confirmationSent"] is not False or card.get("pendingConfirmation")
            or not all(_int(card[k]) for k in ("round","slot","screenSlot","shopLevel","price","fundsBefore"))
            or card["round"] != rnd or not isinstance(card["id"], str) or not card["id"]
            or card["price"] > card["fundsBefore"] or not _placement(card)
            or command["name"] not in ("buy","g.buy","reward") or not _int(policy)
            # AlphaBackend.reward_view retains the six-slot engine space.
            # The third visible reward is not necessarily engine index 2.
            or policy != card["slot"] or policy >= 6
            or (reward and (card["price"] != 0 or card["kind"] != "chess"))
            or (not reward and card["price"] == 0)):
        return False
    mapping = result["slotMap"]
    if (mapping != dict(policy=policy,engine=card["slot"],screen=card["screenSlot"])
            or not all(_int(v) for v in mapping.values())):
        return False
    board = result["verifiedBoard"]
    if (not _board(board, rnd, card["fundsBefore"]) or board["modeId"] != intro["mode"]
            or board["bandId"] != intro["band"]):
        return False
    boss = rnd in (14, 15)
    ready = clock.layout_reserve(0, boss=boss)
    base = max(30,scan_window(True,rnd,device=="pc",board["modeId"],())["baseSec"])
    reserve = max(base+ready,clock.recovery_reserve(boss=boss))
    left = row["timeLeftSec"]
    if (not _time(left) or result["fullWindow"] != dict(baseSec=base,readySec=ready,
            scanSec=round(reserve-ready,3),reserveSec=reserve)):
        return False
    if result["continuation"] == "ready":
        second = result["confirmedBoard"]
        return (5 < left <= reserve and board["deployed"] == board["cap"] and board == second
                and _board(second,rnd,card["fundsBefore"])
                and _ready_proof(result["ready"], dict(mode=board["modeId"],round=rnd)))
    return (result["continuation"] == "rescan" and left > reserve
            and "confirmedBoard" not in result and "ready" not in result)


def _native(folder, pid, zone):
    """Keep file order for equal timestamps. The outer action ID is allocated
    before its child, but its failed completion is logged *after* StopTask.
    """
    if not _int(pid) or pid == 0 or zone is None:
        return []
    events = []
    marker = f"[Px{pid}]".encode()
    paths = [*folder.glob("maafw*.log"), *folder.glob("maafw*.log.gz")]
    for path in sorted(paths, key=lambda p:(p.name=="maafw.log",p.name)):
        with (gzip.open if path.suffix==".gz" else open)(path,"rb") as source:
            for line in source:
                if b"::run_action]" not in line or b"[result=" not in line or marker not in line:
                    continue
                detail = json.loads(line.split(b"[result=",1)[1].rstrip()[:-1])
                if detail["name"] not in _TRACK:
                    continue
                at = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone)
                events.append((at.timestamp(),detail))
    return sorted(events,key=lambda event:event[0])


def _failed(events, row, device):
    result = row["result"]
    reward = result["command"]["name"]=="reward"
    selected = result["reason"]=="shop_confirmation"
    blocked = "shopBlocked" in result
    capacity = "operatorFull" in result
    closed = "buyWindowClosed" in result
    name = "operatorNameUnverified" in result
    if name and (reward or selected or capacity or closed or result["operatorNameUnverified"] is not True):
        return False
    if closed and (reward or selected or capacity or result["buyWindowClosed"] is not True):
        return False
    if capacity and (reward or selected or result["operatorFull"] is not True):
        return False
    if blocked and (not selected or result["shopBlocked"] is not True):
        return False
    trace = [v for v in events if v["name"] in _PURCHASE]
    # A previous successful receipt is written inside its outer Custom
    # callback. Its completion can therefore trail the previous row's t.
    if (trace and trace[0]["name"] in ("Prep.Buy", "Reward.Submit")
            and trace[0]["action"] == "Custom" and trace[0]["success"] is True):
        trace = trace[1:]
    expected = [("Shop.Buy","DoNothing"),("Scene.ShopChoice","DoNothing")]
    if selected:
        expected.extend([("Shop.BuySlot","Click" if device=="adb" else "LongPress"),
                         ("Desktop.ShopBlocked" if blocked else "Shop.ConfirmationUnavailable","StopTask")])
    else:
        last = ("Desktop.OperatorNameUnverified" if name else "Desktop.BuyWindowClosed" if closed
                else "Desktop.OperatorFull" if capacity else "Observe.UnexpectedScreen")
        expected.append((last,"StopTask"))
    expected.append(("Reward.Submit" if reward else "Prep.Buy","Custom"))
    if ([(v["name"],v["action"]) for v in trace] != expected
            or any(v["success"] is not True for v in trace[:-1]) or trace[-1]["success"] is not False):
        return False
    before = [v for v in events[:events.index(trace[0])] if v["name"] in ("Reward.Encode","Prep.Dispatch")]
    if not before or before[-1]["name"] != ("Reward.Encode" if reward else "Prep.Dispatch") or before[-1]["success"] is not True:
        return False
    if selected:
        point = trace[2]["detail"]["point"]
        if (len(point) != 2 or not all(_int(v) for v in point) or trace[2]["box"] != [*point,1,1]
                or (device=="adb" and point != _placement(result["selected"])["center"])):
            return False
    clicks = [v for v in events if v["name"]=="Battle.ClickReady"]
    if result.get("continuation") == "ready":
        return (len(clicks)==1 and clicks[0]["success"] is True
                and events.index(clicks[0]) > events.index(trace[-1]))
    return not clicks


def _continuation(rows,index,events):
    row = rows[index]
    result = row["result"]
    if result.get("continuation") == "ready":
        return True
    nxt = next((r for r in rows[index+1:] if r.get("decision") in _ACTION), None)
    if not nxt or row["round"] != nxt["round"] or nxt["t"] <= row["t"]:
        return False
    # Native times are truncated to milliseconds. Use the next Step as
    # anchor even when it and the previous failed route share a timestamp.
    tail = [v for at,v in events if row["t"]-.001 < at <= nxt["t"]]
    step = next((i for i,v in enumerate(tail) if v["name"]=="Live.Step"),None)
    if step is None or any(v["name"] in _PURCHASE - {"Prep.Buy","Reward.Submit"} for v in tail[:step]):
        return False
    tail = tail[step:]
    # Stop at the first stable ledger observation. A later, separate command
    # may be another legitimate purchase in the same preparation.
    path = []
    for event in tail:
        name = event["name"]
        if name in _PURCHASE or name in ("Prep.Decide","Reward.Encode","Battle.ClickReady"):
            break
        if name in _ROUTE:
            if event["success"] is not True:
                return False
            path.append(name)
        if name=="Prep.State":
            break
    if tuple(path)!=_ROUTE:
        return False
    areas = set(_AREAS) if result["reason"]=="shop_confirmation" else set(result["dirtyAreas"])
    if not areas:
        return True
    if nxt.get("decisionSource")=="scan-clock":
        # The parent audit independently checks the rolling cost, current
        # deployment, same-round Ready receipt, elapsed time and native click.
        board = result.get("verifiedBoard")
        return (nxt["decision"]=="prep" and nxt["command"]=={"name":"ready"}
                and nxt["start"] is False and nxt["deployed"]==nxt["deployCap"]>0
                and (not board or (nxt["deployed"] == board["deployed"] == board["cap"]
                                   and nxt["funds"] == board["funds"] and nxt["stageId"] == board["stageId"])))
    if nxt["decision"]!="holdings refresh":
        return False
    scan = nxt["result"]
    reads = scan["reads"]
    if not isinstance(reads,dict) or not areas.issubset(reads):
        return False
    if scan.get("applied") is False:
        # Unresolved promotion rank may route directly to Ready. Never
        # accept it as a completed inventory, or before a new proposal.
        end = next(i for i,r in enumerate(rows) if r is nxt)
        calibration = next((r for r in rows[index+1:end] if r.get("decision")=="calibration"),None)
        fallback = next((r for r in rows[end+1:] if r.get("decision") in _ACTION),None)
        if (scan.get("shopReconciled") or not calibration or calibration["round"] != row["round"]
                or calibration["result"].get("applied") is not False or not calibration["result"].get("unresolvedBoard")
                or not fallback or fallback["round"] != row["round"] or fallback["decision"]!="prep recovery"
                or fallback["result"].get("reason")!="rank_unverified" or fallback["result"].get("continuation")!="ready"
                or (result.get("verifiedBoard") and fallback["result"].get("verifiedBoard") != result["verifiedBoard"])):
            return False
    elif ("board" in areas and scan["boardSource"]!="screen") or (result["reason"]=="shop_confirmation"
            and (scan.get("shopReconciled") is not True or "rackSlots" in scan or set(reads) != set(_AREAS))):
        return False
    required = ["Holdings.Start",*(_AREAS[k] for k in _AREAS if k in reads),"Holdings.Done"]
    nodes = [v for v in tail if v["name"] in required]
    return ([v["name"] for v in nodes] == required and all(v["success"] is True for v in nodes)
            and tail.index(nodes[0]) > next(i for i,v in enumerate(tail) if v["name"]=="Prep.State")
            and not any(v["name"] in _PURCHASE or v["name"] in ("Reward.Encode","Battle.ClickReady") for v in tail))


def recovery_errors(rows, folder, pid, zone, device, *, strict=False):
    """Do not retroactively require new event fields from legacy sessions."""
    if not strict or not any(r.get("decision")=="prep recovery" for r in rows):
        return set()
    errors, seen = set(), set()
    events = None
    clock = PrepClock()
    intro, prior = {}, None
    for i,row in enumerate(rows):
        kind = row.get("decision")
        if kind in _ENTRY:
            intro = row.get("action" if kind=="match start" else "result") or {}
        if kind=="prep start":
            clock.observe(row)
        if kind!="prep recovery":
            if kind in _ENTRY | _ACTION:
                prior = row.get("t")
            continue
        try:
            rnd, result = row["round"], row["result"]
            reason = result.get("reason")
            if (not isinstance(reason,str) or reason not in _REASONS or not _int(rnd) or rnd<1
                    or (rnd,reason) in seen or result.get("inputReplayed") is not False):
                errors.add("recoveryReason")
                continue
            seen.add((rnd,reason))
            if reason not in _SHOP:
                continue
            if (row["screen"]!="preparation" or not _time(prior) or not _time(row["t"])
                    or prior >= row["t"] or "submitted" in result or "receipt" in result or "scan" in result):
                errors.add("shopRecovery")
                continue
            if reason=="shop_preflight":
                if (result["command"]["name"] not in ("buy","g.buy") or not _int(result["command"]["slot"])
                        or not isinstance(result["dirtyAreas"],list) or not set(result["dirtyAreas"])<=_AREAS.keys()
                        or any(k in result for k in ("selected","ready","confirmationSent","continuation"))):
                    errors.add("shopRecovery")
            elif not _confirmation(row,clock,device,intro):
                errors.add("shopRecovery")
            if events is None:
                try:
                    events = _native(Path(folder),pid,zone)
                except (OSError,EOFError,zlib.error,*_BAD):
                    events = []
            here = [v for at,v in events if prior < at <= row["t"]]
            if not _failed(here,row,device):
                errors.add("shopRecoveryNative")
            if not _continuation(rows,i,events):
                errors.add("shopRecoveryScan")
        except (OSError,*_BAD):
            errors.add("shopRecovery")
        finally:
            prior = row.get("t")
    return errors
