"""Pre-dispatch guard for ArkHarness Prep.Decide. No device or model imports."""
from functools import wraps
from math import isfinite


MAX_FILLS = 2
RESERVE_SECONDS = 14
MOVES = ("move", "g.move")
READY = ("ready", "g.ready")


def _cycle(live):
    visits = live.facts.get("moveVisits", 0)
    if visits >= 2:  # The stock pipeline would go directly to Prep.Ready.
        return True
    if visits != 1:
        return False
    # A short, single-operator loop is conclusive on its first return. ArkHarness
    # includes the full move_position (hand, temp, board and facings) in a request.
    request = live._move_request
    for previous in reversed(live.state.move_history[-4:]):
        if (previous["round"] != request["round"] or previous["uid"] != request["uid"]
                or previous["to"].get("area") != "board"):
            break
        if previous == request:
            return True
    return False


def _tiles(live, match, own):
    """Intersect the game's fixed terrain with both views of the active calibration."""
    stage = match["stageId"]
    board = live.board_calibration(stage)
    field = board.get("deployField", "normal")
    boss = match["round"] in (live.gd.boss_round, live.gd.hidden_round)
    if (board["stageId"] != stage or field != own.get("deployField", field)
            or field not in (("bossLeft", "bossRight") if boss else ("normal",))):
        return {}
    calibrated = set.intersection(*(
        {tuple(p[:2]) for p in board["views"][view]["groundCenters"]}
        for view in ("normal", "drag")))
    # Same own-board coordinates as harness.planning.layout.layout_tiles. Never
    # assume a tile changed by a device is currently available.
    terrain = live.stages[stage]["deployTiles"][field]
    allowed = own.get("deployTiles")
    tiles = {}
    for group, kind in (("melee", "melee"), ("rangedOnly", "ranged")):
        for row, col in terrain[group]:
            if boss:
                if not 2 <= row <= 5:
                    continue
                row, col = row + 7, 20 - col if field == "bossRight" else col
            if ((row, col) in calibrated and type(row) is int and type(col) is int
                    and (allowed is None or allowed.get(f"{row},{col}") == kind)):
                tiles[row, col] = kind
    return tiles


def _single(piece):
    # The current engine counts one slot per chess, including golden units.
    # Never guess a new unit's footprint from its tier or attack range.
    return (all(piece.get(k, 1) == 1 for k in ("deployCost", "deploySlots", "slotCost", "tileCount"))
            and not any(piece.get(k) for k in ("footprint", "occupiedTiles", "occupiedCells")))


def _identity(piece, actual):
    return (piece is not None and type(piece["uid"]) is int and actual is not None
            and (piece["uid"], piece["id"], piece["kind"]) == (actual.uid, actual.id, actual.kind))


def _sixth_options(live):
    """Require five distinct identities in both the ledger and the bond view."""
    st = live.model_state
    own = st["self"]
    if (live.backend.capabilities.adapter != "strong" or
            st.get("config", {}).get("modeId") not in {f"mode_single_{i}" for i in range(17,21)}
            or not 10 <= live.state.round <= 13
            or not any(b["bondId"]=="lethaniaShip" and b["count"]==5 and b["active"]
                       for b in own.get("bonds", []))):
        return set()
    def member(record):
        return "lethaniaShip" in (record.get("bonds") or ())
    regular=[live.gd.chess(p["id"]) for p in own["board"] if p["kind"]=="chess"]
    distinct={r["baseId"] for r in regular if member(r)}
    if len(distinct)!=5:
        return set()
    eligible=set()
    for p in own["hand"]:
        if p and p["kind"]=="chess":
            rec=live.gd.chess(p["id"])
            if member(rec) and rec["baseId"] not in distinct:
                eligible.add(p["uid"])
    return eligible


def _restore_six(live):
    """A single swap at ready or before selling the last eligible reserve."""
    state, st = live.state, live.model_state
    own, track, match = st["self"], live.track, st["match"]
    key=(state.game,state.round)
    if (getattr(live,"_six_attempt",None)==key or live.row.get("decisionSource")=="clock"
            or live.command["name"] not in (*READY,"sell") or state.dirty_areas
            or getattr(state,"pending_action",None) or match["round"]!=state.round
            or own.get("canReady") is not True or own.get("deployCount")!=own.get("deployCap")
            or own.get("deployCount")!=track.deployed_chess_count()
            or len(own["board"])!=len(track.board) or len(own["hand"])!=len(track.hand)
            or getattr(track,"guessed",None) or getattr(track,"unpredicted",None)
            or "g.move" not in live.row.get("legal",[])):
        return
    options=_sixth_options(live)
    selling=live.command["name"]=="sell"
    if not options or (selling and options!={live.command["uid"]}):
        return
    left=live.remaining_seconds()
    if left is not None and (not isfinite(left) or left<=24):
        return
    occupied, seen, incoming = [], set(), []
    for p in own["board"]:
        tile=p["row"],p["col"]
        actual=track.board.get(f"{tile[0]},{tile[1]}")
        if (p["kind"]!="chess" or not _identity(p,actual) or p["uid"] in seen
                or not _single(p)):
            return
        seen.add(p["uid"])
        occupied.append((p,live.gd.chess(p["id"]),tile))
    for p,actual in zip(own["hand"],track.hand):
        if p is None and actual is None:
            continue
        if not _identity(p,actual) or p["uid"] in seen:
            return
        seen.add(p["uid"])
        if p["uid"] in options:
            rec=live.gd.chess(p["id"])
            if (rec["position"]=="RANGED" and not rec.get("tokens") and not rec.get("isDiy")
                    and _single(rec) and _single(p)):
                incoming.append((p,rec))
    if not incoming:
        return
    tiles=_tiles(live,match,own)
    choices=[]
    for old,rec,tile in occupied:
        # Replace only an unequipped, unevolved duplicate. Every unique
        # operator, including at least one copy of any healer, stays on board.
        if (rec["isGolden"] or old.get("items") or rec["position"]!="RANGED"
                or old.get("dir") not in ("UP","DOWN","LEFT","RIGHT")
                or tile not in tiles or not _single(rec)
                or sum(r["baseId"]==rec["baseId"] for _,r,_ in occupied)<2):
            continue
        for new,info in incoming:
            if info.get("rangedTilesOnly") and tiles[tile]!="ranged":
                continue
            choices.append((not info["isGolden"],-info["tier"],rec["tier"],tile,
                            new["uid"],old["dir"]))
    if not choices:
        return
    *_,(row,col),uid,direction=min(choices)
    live._six_attempt=key
    _replace(live,dict(name="move",uid=uid,to=dict(area="board",row=row,col=col),
                       dir=direction),"restore_six")
    if not selling:
        live._six_ready=(key,uid,f"{row},{col}")


def _fill(live, count):
    st = live.model_state
    match, own, track = st["match"], st["self"], live.track
    if (match["round"] != live.state.round or not match.get("stageId")
            or live.state.dirty_areas or own.get("canReady") is not True
            or getattr(live.state, "pending_action", None)
            or getattr(track, "guessed", None) or getattr(track, "unpredicted", None)
            or type(own.get("deployCount")) is not int or own["deployCount"] != count
            or type(own.get("deployCap")) is not int or count >= own["deployCap"]
            or len(own["board"]) != len(track.board) or len(own["hand"]) != len(track.hand)
            or not any(p and p.get("kind") == "chess" for p in own["hand"])):
        return None
    observed = getattr(live, "observed", None)
    if observed is not None and any(observed["self"].get(k) != own.get(k)
                                    for k in ("deployCount", "deployCap", "canReady")):
        return None
    legal = live.row.get("legal")
    if legal and not any(action in legal for action in MOVES):
        return None
    free = _tiles(live, match, own)
    occupied, seen = set(), set()
    for piece in own["board"]:
        row, col = piece["row"], piece["col"]
        actual = track.board.get(f"{row},{col}")
        if (type(row) is not int or type(col) is not int
                or piece["kind"] not in ("chess", "token") or not _identity(piece, actual)
                or piece["uid"] in seen or (row, col) in occupied or not _single(piece)):
            return None
        if piece["kind"] == "chess":
            record = live.gd.chess(piece["id"])
            if not record or not _single(record):
                return None
        seen.add(piece["uid"])
        occupied.add((row, col))
        free.pop((row, col), None)  # Summons occupy tiles without consuming a chess slot.
    choices = []
    sixth = _sixth_options(live)
    for piece, actual in zip(own["hand"], track.hand):
        if piece is None and actual is None:
            continue
        if not _identity(piece, actual) or piece["uid"] in seen:
            return None
        seen.add(piece["uid"])
        if piece["kind"] != "chess":
            continue
        rec = live.gd.chess(piece["id"])
        if (not rec or not rec.get("name") or rec.get("position") not in ("MELEE", "RANGED")
                or rec.get("isDiy") or rec.get("tokens") or not _single(piece) or not _single(rec)):
            continue
        ranged = rec["position"] == "RANGED"
        for (row, col), kind in free.items():
            high = kind == "ranged"
            if ((high and not (ranged or rec.get("placeOnRanged") or rec.get("rangedTilesOnly")))
                    or (not high and rec.get("rangedTilesOnly"))):
                continue
            # Prefer upgraded, higher-tier operators and a nearby tile. Leave
            # ground available for melee, face toward the opposing side.
            distance = min((abs(r-row) + abs(c-col) for r, c in occupied), default=0)
            choices.append((piece["uid"] not in sixth, not rec.get("isGolden"), -rec["tier"], ranged != high,
                            distance, col if ranged else -col, row, piece["uid"], col))
    if not choices:
        return None
    *_, row, uid, col = min(choices)
    return dict(name="move", uid=uid, to=dict(area="board", row=row, col=col), dir="RIGHT")


def _replace(live, command, reason):
    row = live.row
    row.setdefault("proposedCommand", live.command)
    row.setdefault("proposedAction", row.get("action"))
    row.setdefault("proposedActionId", row.get("actionId"))
    moving = command["name"] == "move"
    live.command = command
    live.action = 200 if moving else 0
    action = "g.move" if moving and live.backend.capabilities.adapter == "strong" else command["name"]
    row.update(command=command, action=action, actionId=live.action, decisionSource="placement_guard",
               placementGuard=reason)
    live.facts.update(command=command["name"], moveVisits=0)
    if moving:
        live._move_request = dict(round=live.state.round, position=live.track.move_position(),
                                  uid=command["uid"], to=command["to"], dir=command["dir"])


def _guard(live):
    key = (live.state.game, live.state.round)
    pending = getattr(live, "_placement_pending", None)
    if pending and pending[0] != key:
        live._placement_pending = pending = None
    name = live.command["name"]
    # AlphaArk end does its own complete layout. Clock overrides take precedence.
    if name == "end" or live.row.get("decisionSource") == "clock":
        return
    loop = name in MOVES and _cycle(live)
    if not pending and name not in READY and not loop:
        return
    reason = "cycle" if loop else "vacancy"
    count = live.track.deployed_chess_count()
    attempts = 0
    if pending:
        _, attempts, before, uid, tile = pending
        actual = live.track.board.get(tile)
        if count != before + 1 or actual is None or actual.uid != uid:
            reason = "no_progress"
        else:
            reason = "filled"
    left = live.remaining_seconds()
    if left is not None and (not isfinite(left) or left <= RESERVE_SECONDS):
        reason = "reserve"
    elif attempts < MAX_FILLS and reason != "no_progress":
        try:
            fill = _fill(live, count)
        except (KeyError, TypeError, ValueError, IndexError):
            fill = None  # Incomplete snapshot/calibration: never improvise a device move.
        if fill:
            left = live.remaining_seconds()
            if left is not None and (not isfinite(left) or left <= RESERVE_SECONDS):
                fill, reason = None, "reserve"
        if fill:
            target = fill["to"]
            live._placement_pending = (key, attempts + 1, count, fill["uid"],
                                       f"{target['row']},{target['col']}")
            _replace(live, fill, reason if not pending else "vacancy")
            return
    if not count:
        raise RuntimeError("无法安全补位，已阻止空阵容开战")
    if pending or loop:
        _replace(live, {"name": "ready"}, reason)


def guard_placement(decide):
    """Decorate TimedLive.io_decide before the framework dispatches RepeatedMove."""
    @wraps(decide)
    def guarded(live):
        result = decide(live)
        pending=getattr(live,"_six_ready",None)
        if pending:
            live._six_ready=None
            key,uid,tile=pending
            actual=live.track.board.get(tile)
            if (key==(live.state.game,live.state.round) and actual and actual.uid==uid
                    and not live.state.dirty_areas and live.model_state["self"].get("canReady")
                    and live.model_state["self"].get("deployCount")==live.track.deployed_chess_count()
                    and any(b.get("bondId")=="lethaniaShip" and b.get("count")==6
                            for b in live.model_state["self"].get("bonds",[]))):
                _replace(live,{"name":"ready"},"six_verified")
                return result
        _guard(live)
        if 10<=live.state.round<=13 and live.backend.capabilities.adapter=="strong":
            try:
                _restore_six(live)
            except (KeyError, TypeError, ValueError, IndexError):
                pass  # preserve the policy proposal if the board is incomplete
        return result
    return guarded
