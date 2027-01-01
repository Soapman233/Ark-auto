"""Keep AlphaArk 0.4.0's end-of-turn swaps consistent with the protected roster."""
from copy import deepcopy
from math import isfinite

from desktop_core_guard import STYLES, JOINT_STYLES, SOURCE, _formed, _name, _variant


def _pending_guard(live, current):
    row = live.end.row
    guard = getattr(live, "_core_guard", None)
    pending = guard and guard.get("status") == "pending"
    if not pending and row.get("decisionSource") != SOURCE:
        return False
    state = live.state
    if (not pending or guard["action"] != "end" or guard["game"] != state.game
            or guard["mode"] != state.mode_id or guard["stage"] != state.stage_id
            or guard["round"] != state.round or guard["id"] != row.get("commandId")
            or row.get("decisionSource") != SOURCE
            or guard["board"] != sorted(p["uid"] for p in current)):
        raise ValueError("核心保护与当前整备不一致，已停止阵容调整")
    return True


def _ranks(style, chess, board):
    strongest = {}
    for piece in board:
        name = _name(chess, piece)
        if name in style["core"]:
            variant = _variant(chess, piece)
            strongest[name] = max(strongest.get(name, 0), int(bool(variant and variant[1])))
    return strongest


def _loss(style, chess, before, after, hand, future_hand, observed, derive):
    """Only compare whole final rosters. Temporary removals in a swap chain do not count."""
    current = _ranks(style, chess, before)
    if len(current) < 2:
        return None
    main = style["main"]
    visible = [b for b in observed if b and b.get("bondId") == main]
    if (len(visible) != 1 or visible[0].get("active") is not True or visible[0].get("layerReadFailed")):
        return None
    active = {b["bondId"]:b for b in derive(before,hand) if b["active"]}
    if main not in active or any(visible[0].get(k) != active[main][k] for k in ("count","tier")):
        return None
    future = {b["bondId"]:b for b in derive(after,future_hand) if b["active"]}
    if main not in future:
        return "mainBond"
    if future[main]["tier"] < active[main]["tier"]:
        return "mainTier"
    with_hand = style["id"] == "vision"
    if (_formed(style, before+hand if with_hand else before, chess, active)
            and not _formed(style, after+future_hand if with_hand else after, chess, future)):
        return "formation"
    remaining = _ranks(style, chess, after)
    if current.keys() == set(style["core"]) and remaining.keys() != current.keys():
        return "completeCore"
    if len(remaining) < 2:
        return "lastPair"
    if any(rank and not remaining.get(name) for name,rank in current.items()):
        return "eliteCore"
    return None


def _late_loss(live, current, proposed):
    end = live.end
    own = end.st["self"]
    style = live.style
    if (live.req.get("mode") != "joint" or not live.a.multi or not 10 <= end.rnd <= 15
            or style.get("status") != "rules" or style["id"] not in STYLES | JOINT_STYLES
            or len(current) != own.get("deployCount") or len(current) != own.get("deployCap")
            or len(current) != len(proposed)):
        return None
    from harness.core.bond_derive import can_derive_bonds, derive_bonds
    hand = list(own["hand"])
    if not can_derive_bonds(current, hand, live.gd):
        return None
    board = {p["uid"]:p for p in current}
    for entering, leaving in end.plan["adapterLayout"]["swaps"]:
        slot, = [i for i,p in enumerate(hand) if p and p["uid"] == entering and p["kind"] == "chess"]
        board[entering], hand[slot] = hand[slot], board.pop(leaving)
    if set(board) != {p["uid"] for p in proposed}:
        raise ValueError("收尾换人清单与目标阵容不一致")
    return _loss(style, live.gd.raw["chess"], current, proposed, own["hand"], hand, own["bonds"],
                 lambda cards,held:derive_bonds(cards,live.gd,held))


def _verify_joint(live, *, layout=False):
    """Bind both ends of a native plan to the same visible pieces and clock.

    The native layout preflight rebuilds profiles from current UIDs. An in-place
    promotion keeps the UID, so preflight alone cannot detect a stale proposal.
    """
    end, state = live.end, live.state
    meta = end.plan.get("adapterLayout") or {}
    bound = getattr(end, "joint_roster", None)
    if not (meta.get("native040") and meta.get("source") == "alpha-ark"
            and live.req.get("mode") == "joint" and live.a.multi):
        if layout and bound is not None:
            raise ValueError("收尾阵容的模型来源已变化，未执行调阵")
        return None
    live.guard.check()
    st, own = end.st, end.st["self"]
    deadline = state._deadline
    if (end.rnd != state.round or end.stage != state.stage_id or state.clock_round != end.rnd
            or st["config"]["modeId"] != state.mode_id or st["match"]["round"] != end.rnd
            or st["match"]["stageId"] != end.stage or end.plan["ops"] != []
            or type(deadline) not in (int,float) or not isfinite(deadline)):
        raise ValueError("多人收尾回合或时限不一致，未执行调阵")
    if layout:
        if bound is None:
            raise ValueError("未核实多人收尾阵容，未执行调阵")
        game, limit, original, targets, swaps = bound
        if game != state.game or deadline > limit:
            raise ValueError("多人收尾对局或时限已变化，未执行调阵")
    tracked = live.track.to_screen(include_overflow=True)["self"]
    # preparation_view intentionally hides the overflow queue. Do not add
    # those pieces to the candidate set or count them as visible hand slots.
    if (tracked["board"] != own["board"] or tracked["hand"] != own["hand"]
            or tracked["temp"][:5] != own["temp"][:5]
            or len(own["temp"]) > 5 and own["temp"] != tracked["temp"]
            or layout and not _same(original,tracked)):
        live.mark_holdings_dirty("board", "hand", "temp")
        live.save()
        raise ValueError("调阵前持有棋子或装备已变化，已停止，需重新盘点")
    state.check_prep_time("joint end roster")
    if layout:
        if (end.projected or targets != end.final or targets != end.plan["board"]
                or swaps != meta.get("swaps", [])):
            raise ValueError("收尾阵容或目标位置已变化，未执行调阵")
        return None
    field = {p["uid"]: p for p in own["board"] if p and p["kind"] == "chess"}
    hand = {p["uid"]: p for p in own["hand"] if p and p["kind"] == "chess"}
    uids = [p["uid"] for area in ("board","hand","temp") for p in tracked[area] if p]
    if (len(set(uids)) != len(uids) or any(type(uid) is not int for uid in uids)
            or len(field) != own["deployCount"]):
        raise ValueError("收尾棋子编号或上场人数不一致")
    for entering, leaving in meta.get("swaps", []):
        if (type(entering) is not int or type(leaving) is not int
                or entering not in hand or leaving not in field):
            raise ValueError("收尾换人编号与手牌或场上棋子不一致")
        field[entering], hand[leaving] = hand.pop(entering), field.pop(leaving)
    for target in end.plan["board"]:
        uid = target["uid"]
        piece = field.pop(uid, None)
        if (type(uid) is not int or not piece or any(piece.get(k) != target.get(k)
                for k in ("kind","id","items","boughtRound"))):
            raise ValueError("收尾换人目标与当前棋子不一致")
    if field:
        raise ValueError("收尾换人目标缺少场上棋子")
    return state.game, deadline, tracked


def protect(live):
    """Validate the original request and freeze the core-protected destination."""
    bound = _verify_joint(live)
    _protect_swaps(live)
    if bound is not None:
        plan = live.end.plan
        live.end.joint_roster = bound + deepcopy((plan["board"], plan["adapterLayout"].get("swaps", [])))
        if any(p and p.get("kind")=="token" for p in bound[2]["board"]):
            live.end.summon_origin = deepcopy(_summon_origin(live))


def _protect_swaps(live):
    end = live.end
    plan = end.plan
    meta = plan.get("adapterLayout") or {}
    if not (meta.get("native040") and meta.get("swaps") and meta.get("source") == "alpha-ark"):
        return
    own = end.st["self"]
    current = [p for p in own["board"] if p and p["kind"] == "chess"]
    state = live.state
    tracked = live.track.to_screen(include_overflow=True)["self"]
    if (plan["ops"] != [] or not current or end.rnd != state.round or end.stage != state.stage_id
            or end.st["config"]["modeId"] != state.mode_id or end.st["match"]["round"] != end.rnd
            or end.st["match"]["stageId"] != end.stage
            or any(tracked[k] != own[k] for k in ("board","hand"))):
        raise ValueError("换人前阵容与当前回合不一致，未执行换人")
    reason = "pendingCore" if _pending_guard(live,current) else _late_loss(live,current,plan["board"])
    if not reason:
        return
    live.guard.check()
    # Preserve real current coordinates. The normal layout preflight and Ready
    # receipt still run. Do not carry links from the discarded plan forward.
    plan["board"] = current
    live.backend.policy.preparation.links = []
    meta.update(retained=True, endGuard=reason, proposedSwaps=meta["swaps"], swaps=[], links=[])


def skip_unknown_facing(live):
    """An unchanged roster needs no input. Never invent a direction to pass preflight."""
    _verify_joint(live, layout=True)
    end = live.end
    meta = end.plan.get("adapterLayout") or {}
    if (not meta.get("native040") or meta.get("source") != "alpha-ark" or meta.get("retained") is not True
            or all(p.get("dir") in ("UP","DOWN","LEFT","RIGHT") for p in end.final)):
        return False
    current = [p for p in live.track.to_screen(include_overflow=True)["self"]["board"]
               if p and p["kind"] == "chess"]
    if (end.rnd != live.state.round or end.stage != live.state.stage_id or not current
            or end.st["match"]["round"] != end.rnd or end.st["match"]["stageId"] != end.stage
            or end.st["config"]["modeId"] != live.state.mode_id or end.projected
            or current != end.final or end.plan["ops"] or meta.get("swaps") or meta.get("links")
            or live.backend.policy.preparation.links):
        raise ValueError("收尾阵容已变化，未跳过站位检查")
    live.guard.check()
    end.receipts.update(adapterLayout=meta, rosterSource="alpha-ark", rosterUids=[p["uid"] for p in current],
                        layout=dict(actions=[],skipped="retainedUnknownFacing"))
    return True


def _summon_slots(live, own, current):
    """Only accept hand stacks tied to owners that will stay on the original board."""
    rows = own["hand"] + own["board"] + own["temp"]
    owners = {p["uid"]:p["id"] for p in current}
    counts = {}
    limits = {}
    seen = set()
    for piece in rows:
        if not piece:
            continue
        uid = piece.get("uid")
        if type(uid) is not int or uid <= 0 or uid in seen:
            return False
        seen.add(uid)
        if piece.get("kind") != "token":
            continue
        token, owner, count = piece.get("id"), piece.get("ownerUid"), piece.get("count")
        if (type(owner) is not int or owner not in owners or type(count) is not int or count <= 0
                or not isinstance(token,str) or not token or piece.get("items") != []):
            return False
        if owner not in limits:
            limits[owner] = dict(live.track._placeable_tokens(owners[owner]))
        if token not in limits[owner]:
            return False
        key = (owner,token)
        counts[key] = counts.get(key,0) + count
    return bool(counts) and all(
        total == limits[owner][token] == live.track._token_count(owner,token)
        for (owner,token), total in counts.items())


def _same(a,b):
    # Python equality alone would let True stand in for UID 1.
    if type(a) is not type(b):
        return False
    if isinstance(a,dict):
        return a.keys()==b.keys() and all(_same(a[k],b[k]) for k in a)
    if isinstance(a,(tuple,list)):
        return len(a)==len(b) and all(_same(x,y) for x,y in zip(a,b))
    return a==b


def _summon_origin(live):
    e = live.end
    return (e.row.get("commandId"),e.plan.get("adapterLayout"),e.rnd,e.stage,
            live.state.mode_id,live.state.game,e.st["self"].get("deployField"))


def _summon_pieces(own):
    cells = set()
    for zone in ("board","hand","temp"):
        for p in own[zone]:
            if p is None and zone!="board":
                continue
            if not isinstance(p,dict) or p.get("kind") not in ("chess","token","item"):
                return False
            if zone!="board":
                continue
            row,col = p.get("row"),p.get("col")
            if (p["kind"]=="item" or p["kind"]=="token" and p.get("count")!=1
                    or p.get("dir") not in (None,"UP","DOWN","LEFT","RIGHT")
                    or any(type(n) is not int or n<0 for n in (row,col))
                    or (row,col) in cells):
                return False
            tiles = own.get("deployTiles")
            if tiles is not None and (not isinstance(tiles,dict) or not tiles.get(f"{row},{col}")):
                return False
            cells.add((row,col))
    return True


def _summon_snapshot(live):
    e, state = live.end, live.state
    _verify_joint(live,layout=True)
    meta = e.plan["adapterLayout"]
    own = e.st["self"]
    current = [p for p in own["board"] if p and p["kind"]=="chess"]
    cid = e.row.get("commandId")
    if (not getattr(e,"joint_roster",None) or not isinstance(cid,str) or not cid.strip()
            or not _same(getattr(e,"summon_origin",None),_summon_origin(live)) or meta.get("retained") is not True
            or meta.get("links",[])!=[] or meta.get("swaps",[])!=[] or live.backend.policy.preparation.links
            or not meta.get("native040") or meta.get("source")!="alpha-ark" or not live.a.multi
            or live.req.get("mode")!="joint" or live.income_rules or state.reconnecting
            or getattr(state,"dirty_areas",None)
            or any(getattr(state,k,None) is not None for k in
                   ("pending_action","pending_equipment_reward","pending_mimic_recruit","layout_step"))
            or e.tokens or e.equipment or getattr(e,"queue",None) or getattr(e,"room",None)
            or (e.receipts.get("sidecar") or {}).get("ops")!=[]
            or any(e.receipts.get(k) for k in ("makeRoom","equipment","temp","tail","overflow","summons","removed"))
            or any(k in e.receipts for k in ("ready","layoutTiming"))
            or own.get("canReady") is not True or not current or not _same(current,e.final)
            or not _same(e.plan["board"],current) or not _same(e.joint_roster[3],current)
            or not all(_same(own[k],e.joint_roster[2][k]) for k in ("board","hand","temp"))
            or len(current)!=live.track.deployed_chess_count() or len(current)!=own["deployCount"]
            or len(own["hand"])!=10 or len(own["temp"])!=5
            or not any(p and p.get("kind")=="token" for p in own["board"])
            or not _summon_pieces(own) or not _summon_slots(live,own,current)):
        raise ValueError("保阵时无法核实召唤物、持有区或收尾队列，已停止操作")
    return deepcopy({k:own[k] for k in ("board","hand","temp")})


def skip_retained_summons(live):
    """A retained chess-only projection must not withdraw deployed summons."""
    e = live.end
    origin = getattr(e,"summon_origin",None)
    meta = e.plan.get("adapterLayout") or {}
    if origin is None:
        if (live.req.get("mode")=="joint" and live.a.multi and meta.get("native040")
                and meta.get("source")=="alpha-ark" and meta.get("retained") is True
                and any(p and p.get("kind")=="token" for p in e.st["self"]["board"])):
            raise ValueError("缺少保阵前的召唤物记录，未执行调阵")
        return False
    if not _same(origin,_summon_origin(live)):
        raise ValueError("召唤物保阵指令或模型回执已变化，未执行调阵")
    if meta.get("retained") is not True:
        return False
    before = _summon_snapshot(live)
    if any(k in e.receipts for k in ("layout","retainedSummons","tailSkipped")):
        raise ValueError("召唤物保阵记录重复，已停止收尾")
    proof = dict(commandId=origin[0],game=live.state.game,round=e.rnd,stage=e.stage,
                 mode=live.state.mode_id,before=before)
    e.receipts.update(adapterLayout=dict(meta,swaps=[],links=[]),rosterSource="alpha-ark",
                      rosterUids=[p["uid"] for p in e.final],retainedSummons=proof,
                      layout=dict(actions=[],skipped="retainedSummons"))
    e.summon_proof = deepcopy((_retained_identity(e),proof))
    return True


def _check_summon_proof(live,ready):
    e = live.end
    saved = getattr(e,"summon_proof",None)
    proof = e.receipts.get("retainedSummons")
    layout = e.receipts.get("layout") or {}
    tail = e.receipts.get("tailSkipped")
    if (saved is None or not isinstance(proof,dict) or not _same(saved[0],_retained_identity(e))
            or layout!=dict(actions=[],skipped="retainedSummons")
            or tail not in (None,"retainedSummons") or ready and tail!="retainedSummons"
            or not _same(proof,saved[1])):
        raise ValueError("召唤物保阵凭证缺失或发生变化，已停止收尾")
    now = _summon_snapshot(live)
    if not _same(now,saved[1]["before"]):
        raise ValueError("召唤物保阵后持有区发生变化，已停止收尾")
    if ready:
        proof["after"] = now
    return True


def valid_retained_summons(row,game_num,mode_id):
    """Cross-check the no-input branch against the original END and both inventories."""
    from desktop_core_guard import _summon_limit
    try:
        result, st = row["result"],row["state"]
        proof, own, match = result["retainedSummons"],st["self"],st["match"]
        meta = result["adapterLayout"]
        native = meta["native040"]
        cid = row["commandId"]
        if (row["decision"]!="prep" or row["command"]!={"name":"end"} or row.get("error")
                or row["action"]!="end" or not _same(row["actionId"],0)
                or not row.get("decisionSource") and row["alphaArk"]["action"]["kind"]!="end"
                or not isinstance(cid,str) or not cid.strip() or type(game_num) is not int or game_num<0
                or not isinstance(mode_id,str) or not mode_id.startswith("mode_multi")
                or type(row["round"]) is not int or not 1<=row["round"]<=15
                or not _same(match["round"],row["round"]) or st["config"]["modeId"]!=mode_id
                or not isinstance(match["stageId"],str) or not match["stageId"].strip()
                or type(own["deployCount"]) is not int or own["canReady"] is not True
                or result["layout"]!={"actions":[],"skipped":"retainedSummons"}
                or result["tailSkipped"]!="retainedSummons" or result["rosterSource"]!="alpha-ark"
                or result["sidecar"]["ops"]!=[] or result["ready"]["submitted"] is not True
                or any(k in result for k in ("layoutTiming","proposedRosterUids","normalLayout"))
                or any(result.get(k) for k in ("makeRoom","equipment","temp","tail","overflow",
                                                "summons","skippedSummons","removed","skippedEquipment"))
                or meta["source"]!="alpha-ark" or meta["retained"] is not True
                or meta["mode"]!="coop" or meta["placement"]!="placement-v0.3.0"
                or not (isinstance(meta.get("reason"),str) and meta["reason"].strip()
                        or meta.get("endGuard") in ("pendingCore","mainBond","mainTier","formation",
                                                     "completeCore","lastPair","eliteCore"))
                or meta["links"]!=[] or meta["swaps"]!=[] or native["model"]!="econ-v0.4.0"
                or native["mode"]!="coop" or native["team"] is not False
                or type(native["us"]) is not int or native["us"]<0):
            return False
        seen, owners, counts = set(), {}, {}
        saved = {k:own[k] for k in ("board","hand","temp")}
        if (any(type(v) is not list for v in saved.values())
                or len(saved["hand"])!=10 or len(saved["temp"])!=5 or not _summon_pieces(own)
                or not _same(proof,dict(commandId=cid,game=game_num,round=row["round"],
                                         stage=match["stageId"],mode=mode_id,before=saved,after=saved))):
            return False
        for zone,pieces in saved.items():
            for p in pieces:
                if p is None and zone!="board":
                    continue
                uid,kind = p["uid"],p["kind"]
                if (type(uid) is not int or uid<=0 or uid in seen
                        or not isinstance(p["id"],str) or not p["id"] or not isinstance(p["items"],list)):
                    return False
                seen.add(uid)
                if zone=="board" and kind=="chess":
                    owners[uid]=p["id"]
                if kind=="token":
                    owner,count=p["ownerUid"],p["count"]
                    if type(owner) is not int or type(count) is not int or count<=0 or p["items"]!=[]:
                        return False
                    key=owner,p["id"]
                    counts[key]=counts.get(key,0)+count
        return (0<len(owners)==own["deployCount"] and _same(list(owners),result["rosterUids"])
                and len(saved["board"])>len(owners) and all(owner in owners and _summon_limit(owners[owner],tid)==count
                                                  for (owner,tid),count in counts.items()))
    except (KeyError,IndexError,TypeError,AttributeError,ValueError,ImportError,OSError,RuntimeError):
        return False


def _full_roster(live):
    e = live.end
    own = e.st["self"]
    match = e.st["match"]
    if (live.req.get("mode") != "joint" or not live.a.multi or live.income_rules
            or live.state.round != e.rnd or live.state.stage_id != e.stage
            or match["round"] != e.rnd or match["stageId"] != e.stage
            or live.state.mode_id != e.st["config"]["modeId"] or live.state.reconnecting
            or e.tokens or e.equipment or e.projected or e.plan["ops"]
            or own.get("canReady") is not True or any(own["temp"][5:])
            or len(own["hand"]) != 10 or not all(p and p["kind"] in ("chess","token") for p in own["hand"])):
        return None
    current = [p for p in own["board"] if p and p["kind"] == "chess"]
    uids = [p["uid"] for p in current+own["hand"]]
    if (not current or len(set(uids)) != len(uids) or len(current) != len(e.final)
            or len(current) != own["deployCount"] or len(current) != own["deployCap"]
            or len(current) != live.track.deployed_chess_count()):
        return None
    if any(p["kind"] == "token" for p in own["hand"]):
        if not getattr(e,"joint_roster",None) or not _summon_slots(live,own,current):
            return None
    tracked = live.track.to_screen(include_overflow=True)["self"]
    if any(tracked[k] != own[k] for k in ("board","hand","temp")):
        return None
    return current


def skip_unplaceable(live):
    """Probe only the native, data-only preflight. Never catch an execution failure."""
    e = live.end
    meta = e.plan.get("adapterLayout") or {}
    if not meta.get("native040") or meta.get("source") != "alpha-ark":
        return False
    current = _full_roster(live)
    if not current:
        return False
    try:
        live.choose_end_layout(e.st,e.plan,e.board,e.final,{})
    except ValueError as error:
        if str(error) != "The layout needs a compatible empty board tile or a free hand slot":
            raise
    else:
        return False
    live.guard.check()
    live.backend.policy.preparation.links = []
    e.retained_full = deepcopy(live.track.to_screen(include_overflow=True)["self"])
    e.receipts.update(rosterSource="alpha-ark", rosterUids=[p["uid"] for p in current],
                      adapterLayout=dict(meta, retained=True, proposedSwaps=meta.get("swaps",[]),
                                         links=[], swaps=[]),
                      layout=dict(actions=[],skipped="noFreeSlot"))
    e.retained_proof = deepcopy(_retained_identity(e))
    return True


def _retained_identity(e):
    return (e.row.get("commandId"),e.receipts.get("rosterSource"),e.receipts.get("rosterUids"),
            e.receipts.get("adapterLayout"),e.receipts.get("sidecar"),e.plan.get("adapterLayout"),
            getattr(e,"joint_roster",None))


def check_retained(live, *, ready=False):
    """Recheck before temporary inventory resolution, on its return and before Ready."""
    e = live.end
    if (getattr(e,"summon_proof",None) is not None or "retainedSummons" in e.receipts
            or (e.receipts.get("layout") or {}).get("skipped")=="retainedSummons"
            or e.receipts.get("tailSkipped")=="retainedSummons"):
        return _check_summon_proof(live,ready)
    saved = getattr(e,"retained_full",None)
    proof = getattr(e,"retained_proof",None)
    held = ((e.receipts.get("layout") or {}).get("skipped") == "noFreeSlot"
            or e.receipts.get("tailSkipped") == "noFreeSlot")
    if saved is None and proof is None and not held:
        return False
    meta = e.receipts.get("adapterLayout") or {}
    if (saved is None or proof is None or not held or proof != _retained_identity(e)
            or not _full_roster(live) or getattr(e,"queue",None)
            or live.state.round != e.rnd or getattr(live.state,"pending_action",None)
            or getattr(live.state,"dirty_areas",None) or "ready" in e.receipts
            or e.receipts.get("temp") or e.receipts.get("tail") or (e.receipts.get("sidecar") or {}).get("ops")
            or any(type(uid) is not int for uid in e.receipts["rosterUids"])
            or e.receipts["rosterUids"] != [p["uid"] for p in saved["board"] if p and p["kind"]=="chess"]
            or e.receipts.get("layout") != dict(actions=[],skipped="noFreeSlot")
            or meta.get("retained") is not True or meta.get("links") != [] or meta.get("swaps") != []
            or live.backend.policy.preparation.links
            or any(e.st["self"][k] != saved[k] for k in ("board","hand","temp"))
            or ready and e.receipts.get("tailSkipped") != "noFreeSlot"):
        raise ValueError("满手保阵后的棋盘、手牌或队列已变化，已停止收尾")
    live.guard.check()
    if getattr(e,"joint_roster",None) is not None:
        _verify_joint(live, layout=True)
    return True


def keep_full_tail(live):
    """Do not make a speculative sale to compensate for a layout that never ran."""
    e = live.end
    if not check_retained(live):
        return False
    e.receipts["tailSkipped"] = e.receipts["layout"]["skipped"]
    return True
