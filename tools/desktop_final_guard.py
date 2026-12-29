"""Keep an already formed R14 roster from being broken on the hidden round.

The previous turn must have its own Ready receipt. The current turn must
independently reproduce the formation from the operator and equipment IDs.
No decoder input, action, reward or receipt is inferred from that history.
"""
from math import isfinite

MODE = "mode_multi_abyss"
BAND = "band_bonus"
EXTRA = {"sargon": "swiftShip", "assist": "skillfulShip", "vision": None}
BREAKS = {"stop","match start","match end","match attached","match resumed","ready unverified",
          "prep interrupted","reconnect","match reattached","interrupted action","prep cutoff",
          "manual takeover","prep recovery","deployment unverified"}
INVALID = (AttributeError, IndexError, KeyError, TypeError, ValueError, StopIteration)


def _formed(view, style, gd, rnd, removing=None, *, bench=False, blocked=()):
    from harness.core.bond_derive import can_derive_bonds, derive_bonds
    from desktop_core_guard import _formed as formed, _name
    own, match = view["self"], view["match"]
    sid, main = style["id"],style["main"]
    cap = own["deployCap"]
    board, hand, temp = own["board"], own["hand"], own["temp"]
    shop = own["shop"]
    if (gd.mode_id != MODE or style["status"] != "rules" or sid not in EXTRA
            or view["config"]["modeId"] != MODE or own["bandId"] != BAND or not match["stageId"]
            or type(match["round"]) is not int or match["round"] != rnd
            or type(cap) is not int or not 4 <= cap <= 12 or type(own["deployCount"]) is not int
            or own["deployCount"] != len(board) or len(board) != cap
            or len(hand) != 10 or len(temp) != 5 or own["canReady"] is not True
            or type(own["lp"]) is not int or own["lp"] < 8 or type(own["funds"]) is not int or own["funds"] < 0
            or any(shop.get(n) for n in ("rewardPhase","rewardPending","rewardOffer","levelPreview"))
            or any(p and (p["kind"] != "item" or not gd.item(p["id"])) for p in temp)
            or not can_derive_bonds(board, hand, gd)):
        return None
    all_cards = board + [p for p in hand if p]
    uids = [p["uid"] for p in all_cards + [p for p in temp if p]]
    if (len(set(uids)) != len(uids) or any(type(i) is not int or i <= 0 for i in uids)
            or any(p["kind"] != "chess" or not gd.chess(p["id"]) or not isinstance(p["items"],list)
                   or any(not gd.item(k) for k in p["items"]) for p in all_cards)):
        return None
    def active(field, reserve):
        return {b["bondId"]:b for b in derive_bonds(field,gd,reserve) if b["active"]}
    current = active(board,hand)
    needed = [k for k in (main,EXTRA[sid]) if k]
    layers = {}
    for key in needed:
        seen = [b for b in own["bonds"] if b and b["bondId"]==key]
        if len(seen)!=1 or key not in current:
            return None
        b = seen[0]
        if (b["active"] is not True or b.get("layerReadFailed")
                or type(b["layers"]) is not int or not 0 <= b["layers"]
                or any(type(b[k]) is not int or b[k] != current[key][k] for k in ("tier","count"))):
            return None
        layers[key] = b["layers"]
    if not any(layers.values()):
        return None
    chess = gd.raw["chess"]
    def members(field,reserve):
        return field + [p for p in reserve if p] if sid=="vision" else field
    if not formed(style,members(board,hand),chess,current):
        return None
    if removing is None:
        return layers
    targets = [p for p in (board if bench else members(board,hand)) if p["uid"]==removing]
    if len(targets)!=1:
        return None
    target = targets[0]
    name = _name(chess,target)
    if not name:
        return None
    # Keep the prior sale rule, except for copies that AlphaArk has already
    # withdrawn this turn. Vision counts a reserve even when it cannot field.
    copies = [p for p in all_cards if p["uid"]!=removing and _name(chess,p)==name]
    if not bench and any(p in board or sid=="vision" or p["uid"] not in blocked for p in copies):
        return None
    field = [p for p in board if p["uid"]!=removing]
    reserve = [p if p and p["uid"]!=removing else None for p in hand]
    if bench:
        # The proposal requests the first vacancy. Track stores a withdrawn
        # operator in the rightmost vacancy. Neither slot makes it fieldable.
        if None not in hand:
            return None
        reserve[len(hand)-1-hand[::-1].index(None)] = target
    if formed(style,members(field,reserve),chess,active(field,reserve)):
        return None
    if bench or copies:
        from harness.planning.layout import layout_tiles, permits, piece_features
        side, tiles = own["deployField"], own["deployTiles"]
        if side not in ("bossLeft","bossRight"):
            return None
        known = layout_tiles(gd.stage(match["stageId"]), side)
        occupied = {f"{p['row']},{p['col']}" for p in board}
        if (not tiles or len(occupied)!=len(board) or not occupied <= tiles.keys()
                or any(known.get(k)!=v or v not in ("melee","ranged") for k,v in tiles.items())):
            return None
        occupied.remove(f"{target['row']},{target['col']}")
        free = [tuple(map(int,k.split(","))) for k in tiles if k not in occupied]
        # Every legal one-piece refill matters, including a different operator
        # or an item-granted bond. Never count the proposed withdrawal itself.
        for i,p in enumerate(hand):
            if not p or p["uid"] in blocked:
                continue
            spec = piece_features(gd.chess(p["id"]))
            tile = next((t for t in free if permits(tiles,spec,t)),None)
            if tile is None:
                continue
            refill = field + [dict(p,row=tile[0],col=tile[1],dir="RIGHT")]
            remaining = reserve.copy()
            remaining[i] = None
            if formed(style,members(refill,remaining),chess,active(refill,remaining)):
                return None
    return name, layers


def _removal(command, own, uid):
    if type(uid) is not int or uid<=0 or type(command.get("uid")) is not int:
        return None
    if command == dict(name="sell",uid=uid):
        return dict(kind="sell",uid=uid)
    if None in own["hand"]:
        dest = dict(area="hand",idx=own["hand"].index(None))
        if (command == dict(name="move",uid=uid,dir="RIGHT",to=dest)
                and type(command["to"]["idx"]) is int):
            return dict(kind="bench",uid=uid,to=dest)
    return None


def _prior(row, style, gd):
    from desktop_core_guard import _ready_proof, _roster_proof
    if (row.get("round")!=14 or row.get("decision")!="prep" or not row.get("commandId")
            or row.get("command") not in ({"name":"end"},{"name":"ready"})):
        return None
    view, result = row["state"], row["result"]
    if not _formed(view,style,gd,14) or any(result.get(k) for k in ("makeRoom","tail","overflow","removed")):
        return None
    stage = view["match"]["stageId"]
    guard = dict(mode=MODE,round=14,stage=stage,board=sorted(p["uid"] for p in view["self"]["board"]))
    if row["command"]["name"]=="end":
        if not _roster_proof(result, guard):
            return None
        result = result["ready"]
    if not _ready_proof(result, guard):
        return None
    proof = result["readyProof"]
    times, ms = proof["hudSeconds"], proof["clickBudgetMs"]
    if (proof.get("modeId")!=MODE or not isinstance(times,list) or len(times)!=2
            or any(type(i) is not int for i in times) or not 3<times[1]<=times[0]<=195
            or type(ms) is not int or not 3000<ms<=1000*times[1]):
        return None
    return style["id"], stage, row["commandId"]


def observe(live, row):
    if row.get("decision") in BREAKS or row.get("screen")=="disconnect":
        live._formed_last = None
    if (row.get("round")!=14 or row.get("decision")!="prep"
            or row.get("command") not in ({"name":"end"},{"name":"ready"})):
        return
    live._formed_last = None
    try:
        if (live.a.multi and live.state.mode_id==MODE and live.state.round==14
                and live.state.band_id==BAND and not live.state.dirty_areas
                and not live.state.reconnecting and live.style["id"] in EXTRA):
            verified = _prior(row,live.style,live.gd)
            if verified and live.state.stage_id==verified[1]:
                live._formed_last = (live.state.game, *verified)
    except INVALID:
        return


def loss(live, view, uid, name, conflicts, *, direct=False):
    prior = getattr(live,"_formed_last",None)
    if not prior:
        return False
    try:
        s, style, row = live.state,live.style,live.row
        if (not live.a.multi or s.round!=15 or s.clock_round!=15 or s.holdings_round!=15
                or s.mode_id!=MODE or s.band_id!=BAND or s.stage_id!=view["match"]["stageId"]
                or live.req.get("style")!=style["id"] or live.req.get("modeId")!=MODE
                or live.req.get("commander")!=BAND or s.game!=prior[0]
                or prior[1:3]!=(style["id"],s.stage_id) or prior[3]==row["commandId"]
                or conflicts or live.backend.turn!=(s.game,15)
                or getattr(live,"_ready_attempt",None)==(s.game,15)
                or live.req.get("finishLayoutOnly") or live.model_state!=view
                or any(live.facts.get(k) for k in ("rewardVisible","rewardPending","equipmentReward",
                                                  "levelPreview","ending","upgradePending","mimic"))):
            return False
        action = _removal(live.command,view["self"],uid)
        blocked = live.backend.benched
        if not action or not isinstance(blocked,set) or any(type(i) is not int or i<=0 for i in blocked):
            return False
        loss = _formed(view,style,live.gd,15,uid,bench=action["kind"]=="bench",blocked=blocked)
        if not loss or loss[0]!=name:
            return False
        hud = live.observed["self"]
        if (hud.get("canReady") is not True or hud.get("lp")!=view["self"]["lp"]
                or hud.get("bandId") not in (None,BAND) or hud["shop"].get("levelPreview")):
            return False
        for key,n in loss[1].items():
            seen=[b for b in hud["bonds"] if b and b["bondId"]==key]
            if (len(seen)!=1 or seen[0].get("layerReadFailed") or type(seen[0]["layers"]) is not int
                    or seen[0]["layers"]!=n or seen[0].get("active") is False):
                return False
        return _margin(row, direct=direct)
    except INVALID:
        return False


def _margin(row, *, direct=False):
    left, reserve = row.get("timeLeftSec"), row.get("reserveSec")
    return (all(type(v) in (int,float) and isfinite(v) for v in (left,reserve))
            and 26 <= reserve < left <= 215 and (direct or reserve+7 <= left))


def ready_only(row):
    """The last seven seconds above reserve permit protection without layout."""
    return _margin(row, direct=True) and not _margin(row)


def _withdrawn(rows, view, *, rnd=15, band=BAND):
    """Rebuild AlphaArk's same-turn hand exclusions from direct move receipts."""
    from desktop_move_audit import _receipts, _MissingProof
    hand = {p["uid"]:p["id"] for p in view["self"]["hand"] if p}
    result = set()
    for row in rows:
        cmd = row.get("command") or {}
        uid = cmd.get("uid")
        if (row.get("round")!=rnd or row.get("decision")!="prep" or row.get("decisionSource")
                or cmd.get("name")!="move" or uid not in hand or (cmd.get("to") or {}).get("area")!="hand"):
            continue
        state = row["state"]
        if (state["match"]["stageId"]!=view["match"]["stageId"] or state["config"]["modeId"]!=MODE
                or state["self"]["bandId"]!=band or not row.get("commandId")
                or _removal(cmd,state["self"],uid)!=row["alphaArk"]["action"]
                or not any(p["uid"]==uid and p["id"]==hand[uid] for p in state["self"]["board"])):
            continue
        try:
            move, = _receipts(row, True, False, False, False)
        except (OSError, _MissingProof):
            continue
        if move.op=="bench":
            result.add(uid)
    return result


def audit_loss(row, records, style, gd):
    """Recompute both states and bind to one prior ready, with no device access."""
    try:
        index = next(i for i,r in enumerate(records) if r is row)
        previous = [(i,r) for i,r in enumerate(records[:index]) if r.get("round")==14
                    and r.get("decision")=="prep" and r.get("command") in ({"name":"end"},{"name":"ready"})]
        if len(previous)!=1 or any(r.get("decision") in BREAKS or r.get("screen")=="disconnect"
                                    for r in records[previous[0][0]+1:index]):
            return False
        proof = _prior(previous[0][1],style,gd)
        summary = row["coreGuard"]
        uid = summary["uid"]
        action = _removal(row["proposedCommand"],row["state"]["self"],uid)
        if (not proof or row["round"]!=15 or summary["reason"]!="finalFormationLoss"
                or proof!=(style["id"],row["state"]["match"]["stageId"],row["priorFormationId"])
                or row["commandId"]==proof[2] or not _margin(row, direct=row["command"]=={"name":"ready"})
                or not action or row["alphaArk"]["action"]!=action):
            return False
        blocked = _withdrawn(records[previous[0][0]+1:index], row["state"])
        loss = _formed(row["state"],style,gd,15,uid,bench=action["kind"]=="bench",blocked=blocked)
        return bool(loss and loss[0]==summary["name"])
    except INVALID:
        return False
