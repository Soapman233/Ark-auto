"""Offline evidence check for one R15 board shift after a confirmed layout.

Inputs are normalized records, never a live Track. The caller must supply
independent screen reads, original scores and a complete native input journal.
UIDs come from the ledger, not OCR. The screen must uniquely corroborate the
moving card. Unknown identity, equipment or facing is a failed observation.

Times are integer milliseconds on one monotonic clock. No capture, input,
ready decision or authentication of the recorder is performed here.
"""
import re

from ark_move_policy import STAGES, moved
from ark_own_board import _LAST, _OPERATOR, _TOKENS
from ark_route_cost import operators, positive, require
from desktop_facing import pc_blind_tiles
from desktop_ready import consistent_hud


MIN_SCORE = .95  # Conservative evidence floor for this offline experiment.
_SCOPE = "session game taskId commandId device modeId stageId deployField seat round"
_PIECE = "uid kind id ownerUid count items"
_FRAME = ("scope capturedMs observedMs inputCount sha256 origin actor screen blocked conflict round "
          "roundScore hudSec timerScore deployCount deployScore cells ledger")


def _keys(obj, fields):
    require(type(obj) is dict and obj.keys() == set(fields.split()), "incomplete or extra evidence")


def _same(a, b):
    # Equality alone confuses True, 1 and 1.0. All accepted structures are bounded.
    if type(a) is not type(b):
        return False
    if type(a) is dict:
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if type(a) is list:
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _hex(value, size):
    return type(value) is str and len(value) == size and re.fullmatch("[a-f0-9]+", value)


def _scope(s):
    _keys(s, _SCOPE)
    require(type(s["session"]) is str and s["session"].strip() and
            type(s["game"]) is int and s["game"] >= 0 and positive(s["taskId"]) and
            _hex(s["commandId"], 32) and s["device"] in ("pc", "adb") and
            s["modeId"] == "mode_multi_abyss" and s["deployField"] in ("bossLeft", "bossRight")
            and type(s["stageId"]) is str and s["stageId"] in STAGES
            and _same(s["seat"], 0) and _same(s["round"], 15), "not own final seat")


def _inventory(ledger, board, moving):
    """Rebind every UID including equipment. Tokens never supply a spare UID."""
    _keys(ledger, "board hand temp dirtyAreas pendingAction pendingFacing unresolvedSale")
    require(ledger["dirtyAreas"] == [] and ledger["pendingAction"] is None
            and ledger["pendingFacing"] is False and ledger["unresolvedSale"] is False,
            "pending action or unresolved layout")
    for key, size in (("board", len(board)), ("hand", 10), ("temp", 5)):
        require(type(ledger[key]) is list and len(ledger[key]) == size, "incomplete inventory")
    # Overflow or a pending item in temporary storage is outside this prototype.
    require(all(p is None for p in ledger["temp"]), "temporary inventory")
    by_uid = {row[0]: row for row in board}
    owners = operators(board)
    seen, items = set(), {}

    def unique(uid):
        require(positive(uid) and uid not in seen, "duplicate or missing UID")
        seen.add(uid)

    for zone in ("board", "hand"):
        for p in ledger[zone]:
            if p is None and zone == "hand":
                continue
            _keys(p, _PIECE + (" row col dir" if zone == "board" else ""))
            uid, cid, kind = p["uid"], p["id"], p["kind"]
            unique(uid)
            require(type(cid) is str and positive(p["count"]), "unreadable inventory")
            if kind == "chess":
                card = _OPERATOR.fullmatch(cid)
                require(card and card[2].isdigit() and 0 < int(card[2]) <= _LAST[int(card[1])]
                        and p["ownerUid"] is None and p["count"] == 1, "unbound operator")
                require(uid == moving or cid[:-2] != owners[moving][:-2], "ambiguous operator family")
            else:
                owner = p["ownerUid"]
                require(kind == "token" and positive(owner) and owner in owners and p["items"] == []
                        and cid.startswith("token_")
                        and cid[6:] in _TOKENS.get(owners[owner].removeprefix("chess_char_")[:-2], ()),
                        "unbound summon")
            require(type(p["items"]) is list and len(p["items"]) <= 2, "unknown equipment")
            for item in p["items"]:
                _keys(item, "uid id")
                unique(item["uid"])
                require(type(item["id"]) is str and re.fullmatch("chess_item_[1-6]_[0-9]{2}_e_[ab]", item["id"]),
                        "unreadable item")
            if zone == "board":
                require(uid in by_uid and p["count"] == 1 and positive(p["row"]) and positive(p["col"])
                        and list(by_uid[uid]) == [uid, f'{p["row"]},{p["col"]}', p["dir"], kind, cid, p["ownerUid"]],
                        "ledger does not describe requested board")
                items[uid] = p["items"]
    return dict(hand=ledger["hand"], temp=ledger["temp"], items=items)


def _frame(f, scope, board, empty, uid, *, first):
    _keys(f, _FRAME + (" layout" if first else ""))
    require(_same(f["scope"], scope) and positive(f["capturedMs"]) and positive(f["observedMs"])
            and f["capturedMs"] <= f["observedMs"] and type(f["inputCount"]) is int and f["inputCount"] >= 0
            and _hex(f["sha256"], 64) and f["origin"] == "screen" and f["actor"] == "self"
            and f["screen"] == "preparation" and f["blocked"] is False and f["conflict"] is False
            and _same(f["round"], 15) and _same(f["deployCount"], len(operators(board)))
            and positive(f["hudSec"]), "unusable frame")
    if first:
        layout = f["layout"]
        _keys(layout, "scope commandId confirmedMs confirmed inputCount")
        require(_hex(layout["commandId"], 32) and layout["commandId"] != scope["commandId"]
                and _same(layout["scope"], dict(scope, commandId=layout["commandId"]))
                and _same(layout["inputCount"], f["inputCount"])
                and layout["confirmed"] is True and positive(layout["confirmedMs"])
                and layout["confirmedMs"] < f["capturedMs"], "layout not confirmed")
    inventory = _inventory(f["ledger"], board, uid)
    scores = [f["roundScore"], f["timerScore"], f["deployScore"]]
    cells = f["cells"]
    require(type(cells) is dict and cells.keys() == {empty, *(p[1] for p in board)}, "missing visual coverage")
    for pos, row in cells.items():
        require(type(row) is dict and row.get("frameSha") == f["sha256"] and row.get("origin") == "screen",
                "cached or unrelated cell")
        if pos == empty:
            _keys(row, "frameSha origin p_empty")
            scores.append(row["p_empty"])
    for u, pos, direction, kind, cid, _ in board:
        row = cells[pos]
        _keys(row, "frameSha origin p_empty candidateIds confidence dir dir_confidence"
              + (" tier_confidence items itemScore" if kind == "chess" else ""))
        require(type(row["p_empty"]) in (int, float) and 0 <= row["p_empty"] <= 1 - MIN_SCORE
                and row["candidateIds"] == [cid] and row["dir"] == direction, "ambiguous tile or direction")
        scores.extend((1 - row["p_empty"], row["confidence"], row["dir_confidence"]))
        if kind == "chess":
            require(row["items"] == [item["id"] for item in inventory["items"][u]], "equipment mismatch")
            scores.extend((row["tier_confidence"], row["itemScore"]))
    require(all(type(v) in (int, float) and MIN_SCORE <= v <= 1 for v in scores), "weak or absent score")
    return inventory, min(scores)


def _journal(motion, before, after, expected):
    """No extra sale, withdrawal, duplicate command or unresolved late swipe."""
    events = motion["events"]
    require(type(events) is list and 4 <= len(events) <= 64
            and after["inputCount"] - before["inputCount"] == len(events), "incomplete journal")
    prior = before["observedMs"]
    names = []
    for event in events:
        _keys(event, "event startMs atMs ok")
        require(event["ok"] is True and positive(event["startMs"]) and positive(event["atMs"])
                and prior <= event["startMs"] < event["atMs"], "failed or unordered gesture")
        prior = event["atMs"]
        names.append(event["event"])
    resumed = names[-1] == "resumeFacing"
    if resumed:
        names.pop()
    require(names[0] == "press" and names[1:-2] and all(n == "drag" for n in names[1:-2])
            and names[-2:] == ["release", "facing"], "not a single board gesture")
    require(_same(motion["receipt"], dict(expected, resumed=resumed)), "wrong native receipt")
    require(before["observedMs"] < events[0]["startMs"] and prior < after["capturedMs"],
            "frame overlaps a gesture")
    return prior


def verify(base, target, before, motion, after):
    """Return a scoped offline observation or raise ValueError. See synthetic fixture.

    base and target use ark_personal six-field rows. Frame cells contain only
    unsmoothed visual evidence in logical board coordinates. inputCount counts
    all raw inputs, including retries. The sole optional extra is a completed
    direction retry before the final image, with a separate journal entry.
    """
    old_piece, new_piece = moved(base, target)  # Includes ark_personal.validate.
    _keys(motion, "scope events receipt")
    scope = motion["scope"]
    _scope(scope)
    uid, dst, facing, _, cid, _ = new_piece
    src = old_piece[1]
    source, dest = [list(map(int, cell.split(","))) for cell in (src, dst)]
    if scope["device"] == "pc":
        avoid = pc_blind_tiles(dict(config=scope, match=scope, self=scope))
        require(tuple(source) not in avoid and tuple(dest) not in avoid, "unobservable PC tile")
    old, pre = _frame(before, scope, base, dst, uid, first=True)
    new, post = _frame(after, scope, target, src, uid, first=False)
    require(_same(old, new), "hand, summon or equipment changed")
    require(before["sha256"] != after["sha256"] and
            consistent_hud([before["hudSec"], after["hudSec"]], after["capturedMs"] - before["capturedMs"])
            and after["observedMs"] < min(f["capturedMs"] + f["hudSec"] * 1000 for f in (before, after)),
            "reused frame or invalid clock")
    physical = facing
    if scope["deployField"] == "bossRight":
        physical = {"LEFT": "RIGHT", "RIGHT": "LEFT"}.get(facing, facing)
    expected = dict(scope=scope, op="move", uid=uid, id=cid, fromRow=source[0], fromCol=source[1],
                    row=dest[0], col=dest[1], facing=facing, physicalFacing=physical,
                    submitted=True, facingSwipes=1)
    last = _journal(motion, before, after, expected)
    return dict(status="observed", scope=scope.copy(), uid=uid, id=cid, source=source, target=dest,
                facing=facing, round=15, commandId=scope["commandId"], beforeMs=before["capturedMs"],
                captureMs=after["capturedMs"], observedMs=after["observedMs"], lastGestureMs=last,
                hudSec=after["hudSec"], minScore=min(pre, post), offline=True, verifiedLive=False,
                deviceInputs=0)
