"""A single optional joint END on a verified, full AlphaArk board.

No device APIs. The existing END pipeline owns preflight, layout, deadline
checks, Ready and its receipt. A skipped layout does not count as a move.
"""
from desktop_core_guard import _ready_proof, _roster_proof

SOURCE = "layout-clock"
OPTIONAL = {"buy", "refresh", "level", "sell", "freeze"}
_COUNTER = {"buy": "buys", "sell": "sells", "refresh": "refreshes"}


def _clean(live, view):
    """Require both the current native observation and the model's ledger."""
    state, row = live.state, live.row
    rnd, mode, stage = state.round, state.mode_id, state.stage_id
    own = view["self"]
    cap = own["deployCap"]
    if (not live.a.multi or live.req["mode"] != "joint" or not mode.startswith("mode_multi_")
            or not stage or not state.band_id or type(rnd) is not int or rnd < 1
            or live.req.get("modeId") not in (None, "", mode)
            or live.req.get("commander") not in (None, "", state.band_id)
            or not (state.prep_round == state.clock_round == state.holdings_round == rnd)
            or not live._shop_open or live.facts.get("screen") != "preparation"
            or any(live.facts.get(k) for k in ("rewardVisible", "rewardPending", "equipmentReward",
                                               "levelPreview", "ending", "upgradePending", "mimic"))
            or any((state.dirty_areas, state.shop_level_uncertain, state.reconnecting))
            or any(getattr(state, k, None) is not None for k in (
                "layout_before", "layout_step", "pending_opening", "pending_action", "end_round",
                "pending_upgrade_round", "pending_mimic_recruit", "pending_equipment_reward"))
            or getattr(live, "_ready_attempt", None) == (state.game, rnd)
            or getattr(live, "_desktop_recovery", None) == (state.game, rnd)
            or getattr(live, "pending_trial", None) or getattr(live, "core_conflicts", None)
            or live.income_rules is not False or not live.row.get("commandId")
            or row.get("decision") != "prep" or row.get("decisionSource") or "result" in row
            or row.get("round") != rnd or view != live.model_state or own.get("bandId") != state.band_id
            or type(cap) is not int or not 1 <= cap <= 12 or live.track.deployed_chess_count() != cap):
        return False
    prior = getattr(live, "_core_guard", None)
    if prior and (prior["status"] != "confirmed" or prior["round"] >= rnd):
        return False
    for snapshot in (view, live.observed):
        match, seat = snapshot["match"], snapshot["self"]
        shop = seat["shop"]
        if (snapshot["config"].get("modeId") != mode or match.get("stageId") != stage
                or type(match.get("round")) is not int or match["round"] != rnd
                or seat.get("bandId") not in (None, state.band_id) or seat.get("canReady") is not True
                or type(seat.get("lp")) is not int or seat["lp"] <= 0 or seat["lp"] != own["lp"]
                or type(seat.get("funds")) is not int or seat["funds"] < 0 or seat["funds"] != own["funds"]
                or type(seat.get("deployCount")) is not int or seat["deployCount"] != cap
                or type(seat.get("deployCap")) is not int or seat["deployCap"] != cap
                or type(shop.get("level")) is not int or shop["level"] != own["shop"]["level"]
                or not shop.get("slots") or shop.get("rewardPhase") is not False
                or shop.get("rewardOffer") is not None or shop.get("rewardPending") or shop.get("levelPreview")):
            return False
    # END may sell to free a full hand, resolve overflow, or deploy tokens.
    # No such side effect belongs to the optional early-layout route.
    board, hand, temp = own["board"], own["hand"], own["temp"]
    boss = rnd in (live.gd.boss_round, live.gd.hidden_round)
    if (len(board) != cap or len(hand) != 10 or None not in hand or temp != [None]*5
            or (boss and (own.get("deployField") not in ("bossLeft", "bossRight") or not state.leader_template))
            or (not boss and own.get("deployField") != "normal")):
        return False
    pieces = board + [p for p in hand if p is not None]
    if (not all(p["kind"] == "chess" and type(p["uid"]) is int and p["uid"] > 0
                and p.get("id") and live.gd.chess(p["id"]) for p in pieces)
            or len({p["uid"] for p in pieces}) != len(pieces)
            or any(p.get("dir") not in ("RIGHT", "LEFT", "UP", "DOWN") for p in board)):
        return False
    tiles = {f"{p['row']},{p['col']}" for p in board}
    if len(tiles) != cap or not tiles <= own["deployTiles"].keys():
        return False
    ledger = live.track.to_screen(include_overflow=True)["self"]
    return (all(own[k] == ledger[k] for k in ("board", "hand", "temp"))
            and live.rules.command_end(view) is None)


def _verified(live):
    from harness.adapters.alpha import AlphaBackend, decode

    row = live.row
    act, view = row["alphaArk"], row["state"]
    backend = live.backend
    cmd = live.command
    if (type(backend) is not AlphaBackend or backend.turn != (live.state.game, live.state.round)
            or act.get("ok") is not True or type(act.get("count")) is not int or act["count"] < 2
            or act["action"].get("kind") != cmd["name"] or row["command"] != cmd
            or row["actionId"] != live.action or not _clean(live, view)):
        return False
    counter = _COUNTER.get(cmd["name"])
    if counter and (type(backend.counts[counter]) is not int or backend.counts[counter] <= 0):
        return False
    if cmd["name"] == "buy":
        idx = cmd["slot"]
        slots = view["self"]["shop"]["slots"]
        if type(idx) is not int or not 0 <= idx < len(slots):
            return False
        card = slots[idx]
        seen = live.observed["self"]["shop"]["slots"][idx]
        if (not card.get("id") or card.get("kind") not in ("chess", "item") or card.get("sold") is not False
                or type(card.get("price")) is not int or not 0 < card["price"] <= view["self"]["funds"]
                or any(card[k] != seen.get(k) for k in ("kind", "id", "sold", "price"))):
            return False
    if cmd["name"] == "sell":
        # The dedicated retention policy owns any core sale.
        unit = next(p for p in view["self"]["board"] + view["self"]["hand"] if p and p["uid"] == cmd["uid"])
        if live.gd.chess(unit["id"])["name"] in live.style.get("core", ()):
            return False
    return decode(act["action"], view["self"]) == (live.action, cmd)


def check_once(live):
    """An ambiguous prior attempt cannot be retried as another END."""
    mark = getattr(live, "_economy_end", None)
    if not mark:
        return
    if mark["game"] != live.state.game or mark["round"] > live.state.round:
        raise RuntimeError("提前布阵记录与当前对局不符")
    if mark["round"] == live.state.round and mark["status"] != "rescanned":
        raise RuntimeError("本轮已提前进入布阵，不重复操作")


def consider(live, seconds, reserve, boss):
    """Return True only when the original AlphaArk proposal is replaced."""
    name = live.command["name"]
    if name not in OPTIONAL:
        return False
    own, row = live.model_state["self"], live.row
    cap = own.get("deployCap")
    if own.get("deployCount") != cap or own.get("canReady") is not True:
        return False
    budget = live.clock.end_window(reserve, cap, boss=boss)
    if budget is None:
        return False
    row["economyClock"] = dict(budget, decision="continue", original=name, actionReserveSec=reserve,
                               leftSec=round(seconds, 3))
    if not budget["endSec"] < seconds <= budget["nextSec"]:
        return False
    try:
        if not _verified(live):
            row["economyClock"]["reason"] = "notVerified"
            return False
    except (AttributeError, KeyError, TypeError, IndexError, StopIteration, ValueError):
        row["economyClock"]["reason"] = "incomplete"
        return False
    from harness.adapters.alpha import decode
    from desktop_clock import remaining_seconds
    live.guard.check()
    left = remaining_seconds(live.prep_deadline())
    row["reserveSec"] = budget["endSec"]
    if left is None:
        row["clockUnverified"] = True
    else:
        row["timeLeftSec"] = round(min(left, seconds), 2)
    if left is None or min(left, seconds) <= budget["endSec"]:
        live.replace_command("clock", {"name": "ready"}, None, "ready")
        row["economyClock"].update(decision="ready", reason="shortened",
                                   commitSec=round(left, 3) if left is not None else None)
    else:
        action, command = decode({"kind": "end"}, own)
        live.replace_command(SOURCE, command, action, live.policy_action_name(action))
    # AlphaBackend pre-increments only these counters during prediction.
    # Cancel exactly that one increment; never apply a buy, sale or refresh.
    if name in _COUNTER:
        live.backend.counts[_COUNTER[name]] -= 1
    live.clock.clear_pending()
    if live.command["name"] == "ready":
        return True
    live.model_state = row["state"]
    row["economyClock"].update(decision="end", status="pending", commitSec=round(min(left, seconds), 3))
    live._economy_end = dict(game=live.state.game, round=live.state.round, stage=live.state.stage_id,
                             mode=live.state.mode_id, id=row["commandId"], budget=row["economyClock"].copy(),
                             board=sorted(p["uid"] for p in own["board"]), status="pending")
    return True


def layout_result(result, mark, own):
    """Reconcile each movement with the starting board and the final plan.

    The native withdrawal receipt has no round. It must free a known tile,
    use the correct empty hand slot and be paired with a verified deployment.
    """
    try:
        return _layout_result(result, mark, own)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return None


def _layout_result(result, mark, own):
    timing, layout = result["layoutTiming"], result["layout"]
    full, chosen = timing["fullSteps"], timing["selectedSteps"]
    board = {p["uid"]: ((p["row"], p["col"]), p["dir"]) for p in own["board"]}
    hand = [p["uid"] if p else None for p in own["hand"]]
    if (type(full) is not int or type(chosen) is not int or not 0 <= chosen <= full
            or not all(type(uid) is int and uid > 0 for uid in board)
            or len({pos for pos, _ in board.values()}) != len(board)
            or len(board) != len(own["board"]) or sorted(board) != mark["board"] or len(hand) != 10
            or not _roster_proof(result, mark)
            or any(result.get(k) for k in ("makeRoom", "tail", "overflow", "equipment", "removed", "summons"))
            or not isinstance(layout["actions"], list) or len(layout["actions"]) != chosen):
        return None
    if "skipped" in layout:
        if (layout["skipped"] == "clock" and chosen == 0 and full > 0
                and type(layout.get("moves")) is int and layout["moves"] == full):
            return "skipped"
        return None
    if (chosen == 0 and full) or (chosen < full and own["deployField"] != "normal"):
        return None
    for step in layout["actions"]:
        uid, op = step["uid"], step["op"]
        receipt = step["receipt"]
        tile = receipt["row"], receipt["col"]
        slot = receipt.get("handSlot")
        if (type(uid) is not int or uid not in mark["board"] or receipt.get("submitted") is not True
                or receipt.get("stageId") != mark["stage"] or not all(type(v) is int for v in tile)
                or op not in ("move", "bench", "deploy")
                or (op != "move" and (type(slot) is not int or not 0 <= slot < len(hand)))):
            return None
        if op == "bench":
            if (("round" in receipt and receipt["round"] != mark["round"]) or board[uid][0] != tile
                    or hand[slot] is not None or None in hand[slot + 1:]):
                return None
            del board[uid]
            hand[slot] = uid
            continue
        facing = receipt.get("facing")
        if (type(receipt.get("round")) is not int or receipt["round"] != mark["round"]
                or facing not in ("LEFT", "RIGHT", "UP", "DOWN")
                or type(receipt.get("facingSwipes")) is not int or receipt["facingSwipes"] < 1
                or f"{tile[0]},{tile[1]}" not in own["deployTiles"] or any(t == tile for t, _ in board.values())):
            return None
        if op == "deploy":
            if uid in board or hand[slot] != uid:
                return None
            hand[slot] = None
        elif (type(receipt["fromRow"]) is not int or type(receipt["fromCol"]) is not int
              or board[uid][0] != (receipt["fromRow"], receipt["fromCol"])):
            return None
        board[uid] = tile, facing
    for piece in layout["board"]:
        tile, facing = board[piece["uid"]]
        if (piece["to"] != list(tile) or not all(type(v) is int for v in piece["to"])
                or piece["dir"] != facing):
            return None
    if chosen < full:
        return "short"
    return "full" if chosen else "unchanged"


def observe(live, row):
    """Link the budget to its own ready receipt and actual executed moves."""
    mark = getattr(live, "_economy_end", None)
    if not mark or mark["status"] != "pending":
        return
    if row.get("decision") in ("prep recovery", "stop", "ready unverified", "match end"):
        mark["status"] = "interrupted"
        result = row.get("result") or {}
        if (isinstance(result, dict) and row.get("decision") == "prep recovery" and row.get("round") == mark["round"]
                and result.get("reason") == "layout_picker_missing" and result.get("continuation") == "redecide"
                and result.get("inputReplayed") is False and "ready" not in result
                and getattr(live, "_desktop_recovery", None) == (mark["game"], mark["round"])
                and isinstance(result.get("scan"), dict) and result["scan"].get("boardSource") == "screen"):
            mark["status"] = "rescanned"
        row["interruptedLayout"] = dict(mark["budget"], commandId=mark["id"],
                                        status=mark["status"], shortCompleted=False)
        return
    if row.get("commandId") != mark["id"] or "result" not in row:
        return
    result = row["result"]
    status = None
    try:
        if (live.state.game == mark["game"] and live.state.round == mark["round"]
                and live.state.mode_id == mark["mode"] and live.state.stage_id == mark["stage"]
                and row.get("decision") == "prep" and row.get("decisionSource") == SOURCE
                and row.get("economyClock") == mark["budget"]
                and row.get("command") == {"name": "end"} and row.get("round") == mark["round"]
                and _ready_proof(result["ready"], mark)):
            status = layout_result(result, mark, row["state"]["self"])
    except (AttributeError, KeyError, TypeError, ValueError):
        pass
    mark["status"] = "confirmed" if status else "unverified"
    row.setdefault("economyClock", {}).update(status=mark["status"], layout=status, shortCompleted=status == "short")
