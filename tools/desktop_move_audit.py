"""Offline movement evidence for the joint client.

Match the command, the pre-action roster and the calibrated Maa input sequence.
Maa completion proves input delivery. Only a separate observation can attest to
the resulting deployment count. No device or game libraries are imported here.
"""
from collections import Counter, defaultdict
from datetime import datetime
from functools import lru_cache
import gzip
import json
from math import hypot, isfinite
import os
from pathlib import Path
import re
from typing import NamedTuple
import zlib


_ROOT = Path(os.environ.get("ARK_DESKTOP_REPLAY_ROOT", Path(__file__).resolve().parents[1]))
_KIT = _ROOT / ".runtime/ark-full/ArkHarness"
_BAD = (KeyError, TypeError, IndexError, AttributeError, ValueError, OverflowError,
        OSError, EOFError, zlib.error, StopIteration)
_DIRECTIONS = ("UP", "RIGHT", "DOWN", "LEFT")
_NAMES = {"Board.Deploy", "Board.Begin", "Board.PickHand", "Board.NudgeHand",
          "Board.LiftHand", "Board.MoveToTile", "Board.ReleaseTarget", "Board.ChooseFacing",
          "Board.CancelMove", "Board.CancelDrag", "Board.PlacementWithoutSwipe", "Board.DesktopAfter",
          "Withdraw.Board", "Withdraw.Pick",
          "Withdraw.Click", "Prep.Move", "Battle.ClickReady"}


def _obj(v):
    return v if isinstance(v, dict) else {}


def _check(condition):
    if not condition:
        raise ValueError("inconsistent movement evidence")


def _number(n, minimum=0):
    _check(type(n) is int and n >= minimum)
    return n


def _tile(obj):
    return _number(obj["row"]), _number(obj["col"])


@lru_cache(maxsize=1)
def _names():
    raw = json.loads((_KIT / "data/catalog-newsim.json").read_bytes())["raw"]
    return {(kind, key): "".join(piece["name"].split()).replace("：", ":")
            for kind, table in (("chess", "chess"), ("token", "tokens"))
            for key, piece in raw[table].items() if piece.get("name")}


@lru_cache(maxsize=1)
def _slots():
    return json.loads((_KIT / "calib/slots.json").read_bytes())["hand"]["centersByView"]["normal"]


@lru_cache(maxsize=32)
def _points(stage, field):
    # Same ground/height correction as harness.screen.deploy.tile_point.
    code = re.fullmatch(r"act3autochess_(m[0-9]+)", stage).group(1)
    _check(field in ("normal", "bossLeft", "bossRight"))
    name = code if field == "normal" else f"{code}.{field}"
    board = json.loads((_KIT / f"calib/board.{name}.json").read_bytes())
    _check(board["stageId"] == stage and board.get("deployField", "normal") == field)
    layers = [board]
    while "groundGeometry" in layers[-1]:
        parent = layers[-1]["groundGeometry"]
        _check(len(layers) < 8 and re.fullmatch(r"board(?:\.[\w]+)*\.json", parent))
        layers.append(json.loads((_KIT / "calib" / parent).read_bytes()))
    result = {}
    for key in ("normal", "drag"):
        view = {}
        for layer in reversed(layers):
            view.update(layer["views"][key])
        changes = {_tile(p): p for p in view.get("heightCorrection", [])}
        result[key] = {(r, c): [round(x + changes.get((r,c), {}).get("dx", 0)),
                                round(y + changes.get((r,c), {}).get("dy", 0))]
                       for r, c, x, y in view["groundCenters"]}
    return result


class _Move(NamedTuple):
    op: str
    source: list
    target: list | None
    facing: str | None
    swap: bool
    postcheck: bool = False


class _MissingProof(Exception):
    pass


def _source_proof(p, mode, ident, index, uid, tile, count, before, limit):
    from desktop_bench_review import eligible, agree
    if p.get("sourceCheck") == "native" and "sourceReview" not in p:
        return
    review = _obj(p.get("sourceReview"))
    a, b, gap = _obj(review.get("first")), _obj(review.get("second")), review.get("gapMs")
    if (p.get("sourceCheck") != "reviewed" or not eligible(mode, ident, p.get("round"))
            or not agree(a.get("hint"), b.get("hint")) or a["hint"]["id"] != ident
            or a["hint"]["screenSlot"] != index
            or type(gap) not in (int,float) or not 60 <= gap <= 1250
            or not gap <= p["preflightMs"] <= 2000
            or type(a.get("seconds")) is not int or type(b.get("seconds")) is not int
            or b["seconds"] != before or not before <= a["seconds"] <= min(limit,before+1)):
        raise _MissingProof
    expected = dict(round=p["round"], modeId=mode, uid=uid, stage=p["stage"],
                    row=tile[0], col=tile[1], count=count, tile="empty")
    for sample in (a,b):
        if any(type(sample.get(k)) is not type(v) or sample[k] != v for k,v in expected.items()):
            raise _MissingProof


def _post_review(p):
    review = _obj(p.get("postflightReview"))
    gap, seconds = review.get("gapMs"), review.get("firstHudSec")
    if (set(review) != {"reason", "firstHudSec", "gapMs"}
            or review["reason"] not in ("source_unresolved", "target_unresolved")
            or type(gap) not in (int, float) or not 0 < gap <= 2000
            or gap + p["postflightMs"] > 3500.01
            or type(seconds) is not int
            or not p["afterHudSec"] <= seconds <= min(p["beforeHudSec"], p["afterHudSec"]+2)):
        raise _MissingProof


def _proof(row, index, uid, tile, direction, strict, require_hud, require_source):
    p = _obj(row.get("moveProof"))
    if "noInput" in p:
        raise _MissingProof
    expected = dict(round=row["round"], observedRound=row["round"], sourceIndex=index, uid=uid,
                    row=tile[0], col=tile[1], dir=direction, guarded=True, gesture=True)
    state = row["state"]
    own = state["self"]
    count = _number(own["deployCount"])
    if strict or "observedAfterCount" in p:
        expected["observedAfterCount"] = count + 1
    if strict or "afterRound" in p:
        ident, cap = own["hand"][index]["id"], _number(own["deployCap"], 1)
        expected.update(id=ident, targetId=ident, afterRound=row["round"], stage=state["match"]["stageId"],
                        count=count, cap=cap)
        reserve = row.get("reserveSec")
        if (count >= cap or count != sum(v["kind"] == "chess" for v in own["board"])
                or "%s,%s" % tile not in own["deployTiles"]
                or not all(type(v) in (int, float) and isfinite(v) and v >= 0 for v in
                           (p.get("beforeSec"), p.get("preflightMs"), p.get("postflightMs"), reserve))
                or reserve <= 0 or p["beforeSec"] < (reserve if count else 5)):
            raise _MissingProof
    hud = ("modeId", "beforeModeId", "afterModeId", "beforeHudSec", "afterHudSec")
    source = require_source or "sourceCheck" in p or "sourceReview" in p or "postflightReview" in p
    if require_hud or source or any(k in p for k in hud):
        from desktop_joint_audit import prep_limit
        mode = _obj(state.get("config")).get("modeId")
        limit = prep_limit(mode, row["round"]) if isinstance(mode, str) else None
        before, after = p.get("beforeHudSec"), p.get("afterHudSec")
        if (not limit or type(before) is not int or type(after) is not int
                or not 0 < after <= before <= limit or type(p.get("beforeSec")) not in (float, int)
                or not 0 < p["beforeSec"] <= before):
            raise _MissingProof
        expected.update(modeId=mode, beforeModeId=mode, afterModeId=mode)
        if source:
            _source_proof(p, mode, own["hand"][index]["id"], index, uid, tile, count, before, limit)
        if "postflightReview" in p:
            _post_review(p)
    if any(type(p.get(k)) is not type(v) or p[k] != v for k, v in expected.items()):
        raise _MissingProof


def _withdraw_index(hand, piece):
    # The engine's bench destination is a request. The tracking layer stores
    # the operator in the rightmost free slot after removing its own summons.
    if piece["kind"] == "token":
        for i, card in enumerate(hand):
            if card and card["id"] == piece["id"] and card.get("owner") == piece.get("owner"):
                return i
    return next(i for i in reversed(range(len(hand))) if hand[i] is None or
                (hand[i]["kind"] == "token" and hand[i].get("owner") == piece["uid"]))


def _receipts(row, direct, require_proof, require_hud, require_source):
    """Replay layout steps in order. Intermediate empty tiles can be reused."""
    state, result = row["state"], row["result"]
    match, own = state["match"], state["self"]
    rnd = _number(row["round"], 1)
    stage, field = match["stageId"], own["deployField"]
    _check(_number(match["round"]) == rnd and (field == "normal") == (rnd not in (14, 15)))
    points = _points(stage, field)
    hand = list(own["hand"])
    board = {_tile(p): p for p in own["board"]}
    uids = [_number(p["uid"], 1) for p in hand + list(board.values()) if p is not None]
    _check(len(hand) == len(_slots()) and len(board) == len(own["board"]) and len(set(uids)) == len(uids))
    if direct:
        cmd, model = row["command"], row["alphaArk"]
        pick, dest = model["action"], cmd["to"]
        _check(row["decision"] == "prep" and cmd["name"] in ("move", "g.move")
               and row.get("action", "move") == "move" and _number(row.get("actionId", 200)) == 200
               and model["ok"] is True and pick["kind"] in ("field", "bench")
               and _number(pick["uid"], 1) == cmd["uid"] and pick["to"] == dest
               and (pick["kind"] == "bench") == (dest["area"] == "hand")
               and cmd["dir"] == "RIGHT" and "layout" not in result)
        steps = [dict(uid=cmd["uid"], receipt=result)]
    else:
        layout = result["layout"]
        _check(row["command"]["name"] == "end" and _number(layout["round"]) == rnd
               and layout["stageId"] == stage and not layout.get("skipped") and "moveProof" not in row)
        steps = layout["actions"]
        _check(isinstance(steps, list))
    moves = []
    for step in steps:
        uid, rec = _number(step["uid"], 1), step["receipt"]
        index = next((i for i, p in enumerate(hand) if p and p["uid"] == uid), None)
        origin = next((key for key, p in board.items() if p["uid"] == uid), None)
        piece = hand[index] if index is not None else board[origin]
        tile = _tile(rec)
        facing, swap = rec.get("facing"), False
        withdraw = dest["area"] == "hand" if direct else step["op"] == "bench"
        if direct and withdraw:
            slot = _number(dest["idx"])
            _check(origin is not None)
            # Motion.Swap drags the occupant from hand onto the board.
            if hand[slot] and hand[slot]["kind"] == "chess":
                _check(tile == origin and facing == (piece.get("dir") or "RIGHT"))
                index, piece, swap, withdraw = slot, hand[slot], True, False
        elif direct:
            _check(dest["area"] == "board" and _tile(dest) == tile and "%s,%s" % tile in own["deployTiles"]
                   and (index is None or tile not in board)
                   and (facing == cmd["dir"] or (piece["kind"] == "token" and facing is None)))
        _check(rec["submitted"] is True and not rec.get("alreadyTracked") and rec["stageId"] == stage
               and rec["name"] == _names()[piece["kind"], piece["id"]])
        empty_deploy = index is not None and tile not in board and piece["kind"] == "chess"
        if direct and empty_deploy and (require_proof and field == "normal" or "moveProof" in row):
            _proof(row, index, uid, tile, cmd["dir"], require_proof, require_hud, require_source)
        elif direct and "moveProof" in row:
            raise _MissingProof
        if withdraw:
            op = "bench"
            # withdraw_board has no round field. The command, state, trace
            # interval and source tile must still agree on its identity.
            _check(origin == tile and _number(rec.get("round", rnd)) == rnd
                   and not any(k in rec for k in ("fromRow", "fromCol", "facing", "facingSwipes")))
            slot = _withdraw_index(hand, piece)
            _check(_number(rec["handSlot"]) == slot)
            hand[slot] = board.pop(tile)
            moves.append(_Move(op, points["normal"][tile], None, None, False))
        else:
            _check(_number(rec["round"]) == rnd and (direct or tile not in board or tile == origin))
            swipes = _number(rec["facingSwipes"])
            _check((facing in _DIRECTIONS and swipes == 1)
                   or (piece["kind"] == "token" and facing is None and swipes == 0))
            if index is not None:
                op, source = "deploy", _slots()[index]
                _check(_number(rec["handSlot"]) == index and "fromRow" not in rec and "fromCol" not in rec)
                hand[index] = None
            else:
                op, source = "move", points["normal"][origin]
                _check("handSlot" not in rec and (_number(rec["fromRow"]), _number(rec["fromCol"])) == origin)
                board.pop(origin)
            board[tile] = {**piece, "dir": facing}
            if field == "bossRight":
                facing = {"LEFT": "RIGHT", "RIGHT": "LEFT"}.get(facing, facing)
            moves.append(_Move(op, source, points["drag"][tile], facing, swap,
                               "afterRound" in _obj(row.get("moveProof"))))
        if not direct:
            _check(step["op"] == op and _number(step["ms"], 1))
    if not direct:
        targets = {tuple(p["to"]): (_number(p["uid"], 1), p["dir"]) for p in layout["board"]}
        _check(len(targets) == len(layout["board"])
               and targets == {key: (p["uid"], p.get("dir")) for key, p in board.items()})
    return moves


def _follow_up(row, following, move):
    """Compare the immediate next model view when it exists.

    This catches a tracker that silently rejected a successful gesture. The
    next view can be cached, so it cannot replace a native postflight check.
    """
    if not following or following.get("round") != row["round"]:
        return
    recovery = (move.op == "bench" and following.get("decision") == "prep recovery"
                and _obj(following.get("result")).get("reason") == "deployment_not_sent")
    if not recovery and (following.get("decision") != "prep" or not _obj(following.get("state")).get("self")):
        return
    before = row["state"]["self"]
    rec = row["result"]
    uid = row["command"]["uid"]
    if move.swap or move.op == "deploy":
        piece = before["hand"][rec["handSlot"]]
    else:
        piece = next(p for p in before["board"] if p["uid"] == uid)
    if piece["kind"] != "chess":
        return
    if recovery:
        # No new model view is logged on this path. Reconstruct the source
        # from the *actual* withdrawal slot, not the policy's requested slot.
        # A different operator already in hand is also a legal replacement.
        proof = following["result"]["moveProof"]
        index = _number(proof["sourceIndex"])
        source = piece if index == rec["handSlot"] else before["hand"][index]
        count = _number(before["deployCount"], 1)
        _check(source and source["kind"] == "chess" and source["id"] == proof["id"]
               and source["uid"] == _number(proof["uid"], 1)
               and count == sum(p["kind"] == "chess" for p in before["board"])
               and _number(proof["count"], 1) == count - 1
               and _number(proof["cap"], 1) == _number(before["deployCap"], 1)
               and proof["stage"] == rec["stageId"]
               and proof["modeId"] == row["state"]["config"]["modeId"])
        return
    after = following["state"]["self"]
    # A matching first entry must not hide a second copy on another tile,
    # another unit at the destination, or the same UID still in the hand.
    occupied = [_tile(v) for v in after["board"]]
    uids = [_number(v["uid"], 1) for v in after["board"] + after.get("hand", []) if v is not None]
    _check(len(set(occupied)) == len(occupied) and len(set(uids)) == len(uids))
    change = 0 if move.swap or move.op == "move" else (1 if move.op == "deploy" else -1)
    _check(_number(after["deployCount"]) == _number(before["deployCount"]) + change)
    if move.op == "bench":
        target = after["hand"][rec["handSlot"]]
        _check(not any(p["uid"] == uid for p in after["board"]))
    else:
        target = next(p for p in after["board"] if _tile(p) == _tile(rec))
        _check(target["dir"] == rec["facing"])
    _check(_number(target["uid"], 1) == piece["uid"] and target["id"] == piece["id"])


def _notice(line, owners):
    """Merge only explicit movement ownership claims, including across log rotation."""
    if not (b"Board." in line or b"Withdraw." in line or b"Motion." in line
            or b"Layout.DeploySequence." in line or b"End.Layout" in line):
        return
    if b"[msg=Node.Action." in line and b"[details=" in line:
        data = json.loads(line.split(b"[details=", 1)[1].rstrip()[:-1])
    elif b"PipelineTask node done [result=" in line and b"] [task_id_=" in line:
        raw, tail = line.split(b"[result=", 1)[1].rsplit(b"] [task_id_=", 1)
        data = json.loads(raw)
        data["task_id"] = int(tail.split(b"]", 1)[0])
    else:
        return
    name, aid = _obj(data).get("name"), _obj(data).get("action_id")
    if (type(aid) is not int or aid <= 0 or not isinstance(name, str)
            or not name.startswith(("Board.", "Withdraw.", "Motion.", "Layout.DeploySequence.", "End.Layout"))):
        return
    info = owners.setdefault(aid, {"name": name})
    try:
        _check(name == info["name"])
        for key, minimum in (("task_id", 1), ("parent_task_id", 0)):
            if key in data:
                value = _number(data[key], minimum)
                _check(info.setdefault(key, value) == value)
        if "task_parent" in data:
            parent = data["task_parent"]
            _check(parent is None or _obj(parent).get("kind") == "action")
            value = 0 if parent is None else _number(parent["id"], 1)
            _check(info.setdefault("owner", value) == value)
    except (KeyError, ValueError):
        info["conflict"] = True


def _native(folder, pid, zone, *, navigation=False, require_repeat=False, layout_owners=True):
    _number(pid, 1)
    _check(zone is not None)
    marker = f"[Px{pid}]".encode()
    paths = [*folder.glob("maafw*.log"), *folder.glob("maafw*.log.gz")]
    events, owners = [], {}
    for path in sorted(paths, key=lambda p: (p.name == "maafw.log", p.name)):
        with (gzip.open if path.suffix == ".gz" else open)(path, "rb") as stream:
            for line in stream:
                # Most lines have the fixed [timestamp][INF] prefix. Keep
                # support for other levels, but avoid searching unrelated payloads.
                if not line.startswith(marker, 30) and (line[29:30] == b"]" or marker not in line):
                    continue
                if b"::run_action]" not in line:
                    if (layout_owners and b'"action_id"' in line
                            and line.split(b"]", 2)[-1].startswith(marker)):
                        _notice(line, owners)
                    continue
                if b"[result=" not in line:
                    continue
                header, body = line.split(b"[result=", 1)
                # A process marker in a result or a message is not the log PID.
                if not header.split(b"]", 2)[-1].startswith(marker):
                    continue
                detail = json.loads(body.rstrip()[:-1])
                name = detail["name"]
                if (name not in _NAMES and not (layout_owners and name == "End.Layout")
                        and not name.startswith(("Motion.", "Layout.DeploySequence."))
                        and not (navigation and name.startswith("Scene."))):
                    continue
                # Only native notifications can supply the private ownership evidence.
                detail.pop("_owner", None)
                detail.pop("_outer", None)
                repeats = re.findall(rb"\[data\.repeat=([^\]]*)\]", header)
                indices = re.findall(rb"\[i=([^\]]*)\]", header)
                if ((require_repeat or repeats) and repeats != [b"1"]
                        or indices and indices != [b"0"]):
                    detail["_invalidIteration"] = True
                at = datetime.fromisoformat(line[1:24].decode("ascii")).replace(tzinfo=zone)
                events.append((at.timestamp(), detail))
    events.sort(key=lambda item: item[0])
    if not layout_owners:
        return events
    result, last_step = [], None
    for at, event in events:
        name, aid = event["name"], event.get("action_id")
        if type(aid) is int and aid in owners:
            event["_owner"] = owners[aid]
        if name == "End.Layout":
            # This callback returns after the final step and before Ready.
            if last_step is not None:
                last_step["_outer"] = (aid, event.get("_owner", {}))
            last_step = None
            continue
        if name.startswith("Layout.DeploySequence."):
            last_step = event
        elif name in ("Battle.ClickReady", "Prep.Move"):
            last_step = None
        result.append((at, event))
    return result


def _layout_parents(events):
    """The board runs under each step. Motion dispatch runs under End.Layout."""
    layout_tasks, outer_actions, outer_tasks = set(), set(), set()
    device_tasks, motion_tasks = set(), set()
    children = []
    for _, event in events:
        name = event["name"]
        if name == "Battle.ClickReady":
            continue
        info = event.get("_owner", {})
        _check(not info.get("conflict") and info.get("name", name) == name)
        if not name.startswith("Layout.DeploySequence."):
            children.append((name, info))
            continue
        _check(info.get("parent_task_id", 0) == info.get("owner", 0) == 0)
        if "task_id" in info:
            layout_tasks.add(info["task_id"])
        if "_outer" in event:
            aid, end = event["_outer"]
            _check(not end.get("conflict") and end.get("name", "End.Layout") == "End.Layout")
            if aid is not None:
                outer_actions.add(_number(aid, 1))
            if "task_id" in end:
                outer_tasks.add(end["task_id"])
        board, dispatch = set(), set()
        for child, claim in children:
            motion = child.startswith("Motion.")
            if "owner" in claim:
                parent = _number(claim["owner"], 1)
                if motion:
                    outer_actions.add(parent)
                elif "action_id" in event:
                    _check(parent == _number(event["action_id"], 1))
            if "parent_task_id" in claim:
                (outer_tasks if motion else layout_tasks).add(_number(claim["parent_task_id"], 1))
            if "task_id" in claim:
                (dispatch if motion else board).add(claim["task_id"])
        _check(len(board) <= 1 and device_tasks.isdisjoint(board) and len(dispatch) <= 1)
        device_tasks.update(board)
        motion_tasks.update(dispatch)
        children.clear()
    _check(len(layout_tasks) <= 1 and len(outer_actions) <= 1 and len(outer_tasks) <= 1
           and device_tasks.isdisjoint(motion_tasks) and layout_tasks.isdisjoint(outer_tasks)
           and (device_tasks | motion_tasks).isdisjoint(layout_tasks | outer_tasks))


def _point(value):
    _check(isinstance(value, list) and len(value) == 2)
    return [_number(v) for v in value]


def valid_withdraw_box(box):
    """Withdraw.Icon template and search ROI in the bundled 1280x720 pipeline."""
    if not isinstance(box, (tuple, list)) or len(box) != 4 or any(type(v) is not int for v in box):
        return False
    x, y, w, h = box
    return (w, h) == (43, 56) and 360 <= x <= 1140 - w and 140 <= y <= 580 - h


def _unsent_trace(events, proof, device, now):
    """The failed nested move precedes the sole subsequent native Ready click."""
    from desktop_joint_audit import DEVICE
    _check(device in ("adb","pc"))
    seq = iter(events)
    def take(name, action, success):
        at,ev = next(seq)
        _check(ev["name"]==name and ev["action"]==action and ev["success"] is success)
        return at,ev
    started,_ = take("Motion.Send","DoNothing",True)
    for name in proof["noInput"]["nodes"][:-1]:  # trailing empty timeout has no action
        if name=="Scene.FoldShop":
            _,fold = take(name,"Click",True)
            _check(_point(fold["detail"]["point"])==[1200 if device=="pc" else 1180,675])
        else:
            take(name,"DoNothing",True)
    take("Motion.Deploy","Custom",False)
    ended,_ = take("Prep.Move","Custom",False)
    ready,ev = next(seq)
    _check(ev["name"]=="Battle.ClickReady" and ev["action"] in DEVICE[device] and ev["success"] is True)
    _check(0 < ended-started <= 15 and ended < ready <= now+.002 and next(seq,None) is None)


def _delivery(events, seen, require_ids):
    """Maa allocates parent IDs before children but logs parents last."""
    previous = 0
    for _, event in events:
        if event["name"] == "Battle.ClickReady":
            continue  # Separate Ready task, audited with its own native records.
        _check(not event.get("_invalidIteration"))
        if require_ids or "action_id" in event:
            aid = _number(event["action_id"], 1)
            _check(aid not in seen)
            seen.add(aid)
            if event["action"] in ("TouchDown", "TouchMove", "TouchUp", "Swipe", "Click"):
                _check(aid > previous)
                previous = aid
        detail = _obj(event.get("detail"))
        if event["action"] in ("TouchDown", "TouchMove", "TouchUp", "Swipe", "Click"):
            _check(_number(detail.get("contact", 0)) == 0 and detail.get("only_hover", False) is False)
        if event["action"] in ("TouchDown", "TouchMove"):
            _check(detail.get("auto_up", False) is False)


def _dispatch_cap(row, proof, device, sent, opened):
    """A direct, normal hand deployment was priced before Motion.Send."""
    from desktop_resolution import JointClock
    left, reserve = row.get("timeLeftSec"), row["reserveSec"]
    _check(type(left) in (int, float) and isfinite(left) and left > 0)
    # A fresh clock gives the minimum only. The session may reserve more
    # after a slow deployment. Empty boards still use the five-second gate.
    cold = JointClock(pc=device == "pc").reserve(
        row["command"], left, rnd=row["round"], boss=False, view=row["state"])
    _check(reserve >= cold)
    limit = reserve if proof["count"] else 5
    cap = sent + left
    # Decision rounded to .01s, native timestamps to ms, beforeSec to .001s.
    # Board.Begin precedes both observations. preflightMs is sampled *after*
    # the final budget read, so only an explicit two-read gap is guaranteed.
    available = cap - opened + .007
    if proof["sourceCheck"] == "reviewed":
        review = proof["sourceReview"]
        first, gap = review["first"]["seconds"], review["gapMs"] / 1000
        # The first HUD also caps _Preflight's local deadline. Both clocks
        # must allow starting a review, and the first HUD keeps ticking even
        # if the next frame still displays the same integer. No native clock
        # tolerance here: gapMs rounds to .01 ms and beforeSec to .001 s.
        _check(min(available, first) > limit + 1.25)
        _check(limit < proof["beforeSec"] <= first - gap + .00051)
        available -= gap
    _check(available > limit and available >= proof["beforeSec"])
    return cap


def _trace(events, moves, direct, device, now, *, proof=None, dispatch_row=None):
    _check(device in ("pc", "adb"))
    seq = iter(events)
    deadline_cap = None

    def take(name, action, point=None):
        at, event = next(seq)
        _check(event["name"] == name and event["action"] == action and event["success"] is True)
        if point is not None:
            _check(_point(event["detail"]["point"]) == point)
        return at, event

    sequence = None
    for i, motion in enumerate(moves):
        begin, _ = take("Motion.Send", "DoNothing")
        if motion.swap:
            take("Motion.Swap", "Custom")
        if motion.op == "bench":
            take("Withdraw.Board", "DoNothing")
            take("Withdraw.Pick", "Click", motion.source)
            _, click = take("Withdraw.Click", "Click")
            _check(valid_withdraw_box(click["box"]))
            x, y, w, h = click["box"]
            a, b = _point(click["detail"]["point"])
            # Withdraw.Icon has a fixed search area on the 1280x720 frame.
            # Withdraw.Pick uses a separate calibrated target, not this box.
            _check(x <= a < x + w and y <= b < y + h)
            end, _ = take("Motion.Withdraw", "Custom")
        else:
            take("Board.Deploy", "DoNothing")
            opened, _ = take("Board.Begin", "DoNothing")
            picked, _ = take("Board.PickHand", "TouchDown", motion.source)
            x, y = motion.source
            lift = [x, y-80]
            if device == "pc":
                dx, dy = motion.target[0]-x, motion.target[1]-y
                distance, nudge = hypot(dx, dy), [x-4, y-5]
                if motion.op == "move" and distance >= 32:
                    nudge = [x+round(6*dx/distance), y+round(6*dy/distance)]
                    lift = [x+round(dx/2), y+round(dy/2)]
                take("Board.NudgeHand", "TouchMove", nudge)
            take("Board.LiftHand", "TouchMove", lift)
            take("Board.MoveToTile", "TouchMove", motion.target)
            take("Board.ReleaseTarget", "TouchUp")
            if motion.facing is None:
                take("Board.PlacementWithoutSwipe", "DoNothing")
            else:
                faced, swipe = take("Board.ChooseFacing", "Swipe")
                a, b = _point(swipe["detail"]["begin"])
                dx, dy = {"UP": (0, -182), "DOWN": (0, 235 if device == "pc" else 205),
                          "LEFT": (-182, 0), "RIGHT": (182, 0)}[motion.facing]
                _check(swipe["box"] == [a, b, 1, 1] and swipe["detail"]["end"] == [[a+dx, b+dy]]
                       and max(abs(a-motion.target[0]), abs(b-motion.target[1])) <= 35)
            if motion.postcheck:
                checked, _ = take("Board.DesktopAfter", "DoNothing")
                if proof is not None:
                    # Both successful recognizer callbacks are inside these
                    # intervals. Native completion timestamps have ms precision.
                    _check(motion.facing is not None and
                           proof["preflightMs"] <= (picked - opened) * 1000 + 2 and
                           proof["postflightMs"] <= (checked - faced) * 1000 + 2)
                    if (direct and motion.op == "deploy" and not motion.swap
                            and "beforeSec" in proof and "afterHudSec" in proof):
                        # Both native completions may lag their callbacks. The
                        # first budget already includes time spent reading the
                        # source. The post-drag HUD instead starts at frame entry.
                        deadline_cap = min(picked + proof["beforeSec"],
                                           checked + proof["afterHudSec"] - proof["postflightMs"] / 1000)
                        if "postflightReview" in proof:
                            # A partial frame may have shown the same second.
                            # The first reading must not buy back the elapsed gap.
                            review = proof["postflightReview"]
                            cost = proof["postflightMs"] + review["gapMs"]
                            _check(cost <= (checked - faced) * 1000 + 2)
                            deadline_cap = min(deadline_cap, checked + review["firstHudSec"] - cost / 1000)
                        if dispatch_row is not None:
                            deadline_cap = min(deadline_cap, _dispatch_cap(
                                dispatch_row, proof, device, begin, opened))
            end, _ = take("Motion.Shift" if motion.op == "move" else "Motion.Deploy", "Custom")
        _check(0 < end - begin <= 15 and end <= now + .002)
        if not direct:
            _, step = next(seq)
            group = re.fullmatch(rf"Layout\.DeploySequence\.([1-9][0-9]*)\.{i}", step["name"])
            _check(group and (sequence is None or group[1] == sequence)
                   and step["success"] is True and step["action"] == "Custom")
            sequence = group[1]
    if direct:
        done, _ = take("Prep.Move", "Custom")
        _check(abs(now - done) <= .1)
    elif moves:
        _, click = next(seq)
        _check(click["name"] == "Battle.ClickReady" and click["success"] is True)
        _layout_parents(events)
    _check(next(seq, None) is None)
    return deadline_cap


def move_audit(rows, folder, pid, zone, device, *, require_proof=True, require_hud=False, require_source=False,
               require_repeat=False, deadline_caps=None, withdrawal_times=None, strict_dispatch=False):
    """Return per-round error sets and counts of verified direct moves.

    Layout inputs are checked separately and never increase the gameplay count.
    Set require_proof=False only when inspecting pre-0.4.6 archives.
    Set require_hud=True on 0.5.1+ to reject missing mode and countdown evidence.
    Set require_source=True on 0.5.2+ for the pre-drag source evidence.
    Set strict_dispatch=True with source evidence on 0.7.8+ to constrain
    ordinary direct hand deployments by their pre-dispatch decision clock.
    An optional deadline_caps dict accumulates the earliest native upper
    bound per round for source-verified ordinary hand deployments.
    withdrawal_times maps the exact direct command row to its validated
    Motion.Send and Motion.Withdraw times. Never include layout or swap steps.
    """
    flags, counts = defaultdict(set), Counter()
    try:
        navigation = any(_obj(r.get("result")).get("reason")=="deployment_not_sent" for r in rows)
        layouts = any(_obj(_obj(r.get("result")).get("layout")).get("actions") for r in rows)
        events = _native(Path(folder), pid, zone, navigation=navigation, require_repeat=require_repeat,
                         layout_owners=layouts)
    except _BAD:
        events = []
    cursor = rnd = 0
    seen_actions = set()
    previous = None
    for i, row in enumerate(rows):
        now, decision = row.get("t"), row.get("decision")
        if decision not in ("match start", "match attached", "prep start", "prep", "prep recovery",
                            "prep cutoff", "stop", "match end", "deployment unverified"):
            continue
        if type(row.get("round")) is int and row["round"] > 0:
            rnd = row["round"]
        if decision == "deployment unverified":
            flags[rnd].add("moveProof")
        cmd = _obj(row.get("command")).get("name")
        kind = _obj(_obj(row.get("alphaArk")).get("action")).get("kind")
        result = _obj(row.get("result"))
        direct = (cmd in ("move", "g.move") or "moveProof" in row or
                  (decision == "prep" and (row.get("action") == "move" or
                   (kind in ("field", "bench") and not row.get("decisionSource")))))
        layout = _obj(result.get("layout"))
        unsent = decision=="prep recovery" and result.get("reason")=="deployment_not_sent"
        planned = direct or bool(layout.get("actions")) or unsent
        if type(now) not in (int, float) or not 1_500_000_000 < now < 4_102_444_800:
            if planned:
                flags[rnd].add("moveReceipt")
            continue
        start = cursor
        # The command row is written inside the outer Prep.Move callback,
        # usually one millisecond before Maa logs its successful return.
        while cursor < len(events):
            at, ev = events[cursor]
            if at > now + (.1 if ev["name"] == "Prep.Move" else .002):
                break
            cursor += 1
        trace = events[start:cursor] if previous is not None else []
        previous = now
        if navigation:
            # Other screen navigation, notably Ready, has its own audit.
            # Only the in-flight Board.Deploy task binds the no-input proof.
            filtered,inside = [],False
            for at,ev in trace:
                name = ev["name"]
                if name=="Board.Deploy":
                    inside=True
                if (unsent and inside) or not name.startswith("Scene."):
                    filtered.append((at,ev))
                if name=="Motion.Deploy":
                    inside=False
            trace=filtered
        if unsent:
            from desktop_joint_audit import _deployment_fallback
            try:
                if direct or layout or not _deployment_fallback(row):
                    flags[rnd].add("moveProof")
                else:
                    _delivery(trace, seen_actions, require_source)
                    _unsent_trace(trace,result["moveProof"],device,now)
            except _BAD:
                flags[rnd].add("moveNative")
            continue
        if not planned:
            if any(e["name"] != "Battle.ClickReady" for _, e in trace):
                flags[rnd].update(("moveNative", "moveReceipt"))
            continue
        try:
            moves = _receipts(row, direct, require_proof or require_hud or require_source, require_hud, require_source)
            if direct:
                following = next((r for r in rows[i+1:] if r.get("decision") in
                                  ("prep", "prep start", "holdings refresh", "prep recovery", "stop")), None)
                if following and following.get("decision") == "prep recovery":
                    # Ready logs its own start before the enclosing recovery.
                    # Never carry a hand across another action or a rescan.
                    j = i + 1
                    if rows[j].get("decision") == "starting battle" and rows[j].get("round") == rnd:
                        j += 1
                    if rows[j] is not following:
                        following = None
                _follow_up(row, following, moves[0])
        except _MissingProof:
            flags[rnd].add("moveProof")
            continue
        except _BAD:
            flags[rnd].add("moveReceipt")
            continue
        try:
            _delivery(trace, seen_actions, require_source)
            dispatch = (strict_dispatch and require_source and direct
                        and row["state"]["self"]["deployField"] == "normal")
            cap = _trace(trace, moves, direct, device, now, proof=row.get("moveProof") if require_source else None,
                         dispatch_row=row if dispatch else None)
        except _BAD:
            flags[rnd].add("moveNative")
            continue
        if direct:
            counts[rnd] += 1
            if (withdrawal_times is not None and len(moves) == 1
                    and moves[0].op == "bench" and not moves[0].swap):
                # _trace consumed Motion.Send first and Prep.Move last.
                withdrawal_times[id(row)] = (trace[0][0], trace[-2][0])
            if (require_source and isinstance(deadline_caps, dict) and cap is not None
                    and row["state"]["self"]["deployField"] == "normal"):
                deadline_caps[rnd] = min(cap, deadline_caps.get(rnd, cap))
    return dict(flags), counts
