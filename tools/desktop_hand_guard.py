"""Reserve one additional holdings scan for a verified full-hand joint reward.

Time pressure uses the existing clock. Mimicry Material can separately lack
an executable recruitment even with time left. The native direct Ready flow
owns round verification, input, the single-click lock and the receipt.
"""
from desktop_clock import _AWARDS
from desktop_core_guard import _ready_proof


# EquipmentExecution.reward == "chess". A coupon grants an item and dice
# offer a command, neither of which consumes an operator hand slot.
RECRUIT_ITEMS = frozenset(("chess_item_4_01_e_a", "chess_item_5_02_e_a"))
MIMIC_ITEM = "chess_item_5_03_e_a"
SOURCE = "hand-guard"


def identify(command, own):
    """Match the actual visible rack item and its target. Unknown is not full."""
    if (not isinstance(command, dict) or not isinstance(own, dict)
            or command.get("name") != "equip" or own.get("canReady") is not True):
        return None
    hand, board, rack = (own.get(k) for k in ("hand", "board", "temp"))
    item, target = command.get("itemUid"), command.get("targetUid")
    if (type(item) is not int or type(target) is not int
            or not all(isinstance(a, list) for a in (hand, board, rack))
            or len(hand) != 10 or None in hand or len(rack) != 5
            or type(own.get("deployCount")) is not int or type(own.get("deployCap")) is not int
            or not 0 < own["deployCount"] <= own["deployCap"] <= 12):
        return None
    pieces = hand + board + [p for p in rack if p is not None]
    if (not all(isinstance(p, dict) and type(p.get("uid")) is int and p["uid"] > 0
                and isinstance(p.get("id"), str) and p["id"] for p in pieces)
            or len({p["uid"] for p in pieces}) != len(pieces)
            or any(p.get("kind") not in ("chess", "token") for p in hand + board)
            or sum(p["kind"] == "chess" for p in board) != own["deployCount"]
            or not any(p["kind"] == "chess" and p["uid"] == target for p in hand + board)):
        return None
    item_id = next((p["id"] for p in rack if p and p["uid"] == item and p.get("kind") == "item"), None)
    if item_id in RECRUIT_ITEMS:
        kind = "equip+award"
    elif item_id in _AWARDS["grantItems"]:
        kind = "equip+grant"
    else:
        return None
    return dict(kind=kind, itemUid=item, itemId=item_id, targetUid=target, slots=len(hand))


def mimic_unavailable(gd, own, info):
    """Mirror ArkHarness.apply_equipment for an identified, full hand.

    The native track enumerates operators in rack, hand, board order. A
    guaranteed immediate merge can succeed even without an empty hand slot.
    """
    if not info or info.get("itemId") != MIMIC_ITEM or info.get("kind") != "equip+grant":
        return False
    from harness.core.execution import mimic_recruitment
    command = dict(name="equip", itemUid=info.get("itemUid"), targetUid=info.get("targetUid"))
    selected = identify(command, own)
    if not selected or selected["itemId"] != MIMIC_ITEM:
        return False
    pieces = [p for k in ("temp", "hand", "board") for p in own[k] if p and p["kind"] == "chess"]
    carrier = next(p["id"] for p in pieces if p["uid"] == command["targetUid"])
    if not all(gd.chess(p["id"]) for p in pieces) or not gd.tier_of(carrier):
        return False
    return mimic_recruitment(gd, (p["id"] for p in pieces), carrier, -1) is None


def _verified(live, deployed):
    """The tracker supplies holdings; the current HUD supplies the Ready state."""
    state, row, view = live.state, live.row, live.model_state
    mode, stage, rnd = state.mode_id, state.stage_id, state.round
    if (not live.a.multi or live.req.get("mode") != "joint" or live.req.get("finishLayoutOnly")
            or not mode.startswith("mode_multi_")
            or live.req.get("modeId") not in (None, "", mode)
            or not stage or not state.band_id or live.req.get("commander") not in (None, "", state.band_id)
            or type(rnd) is not int or rnd <= 0 or not (rnd == state.prep_round == state.clock_round == state.holdings_round)
            or live.facts.get("screen") != "preparation" or state.dirty_areas or state.reconnecting
            or state.shop_level_uncertain or view["self"].get("bandId") != state.band_id
            or any(live.facts.get(k) for k in ("rewardVisible", "rewardPending", "equipmentReward",
                                               "levelPreview", "ending", "upgradePending", "mimic"))
            or any(getattr(state, k, None) is not None for k in (
                "layout_step", "layout_before", "pending_action", "end_round", "pending_opening",
                "pending_equipment_reward", "pending_mimic_recruit", "pending_upgrade_round"))
            or live.backend.capabilities.adapter != "alpha-ark" or live.backend.turn != (state.game, rnd)
            or row.get("decision") != "prep" or not row.get("commandId") or row.get("decisionSource")
            or row.get("round") != rnd or "result" in row or row.get("state") != view
            or row.get("actionId") != live.action or row.get("command") != live.command):
        return None
    info = identify(live.command, view["self"])
    alpha = row["alphaArk"]
    if not info or alpha.get("ok") is not True:
        return None
    if not all((live.gd.chess if p["kind"] == "chess" else live.gd.token)(p["id"])
               for p in view["self"]["hand"] + view["self"]["board"]):
        return None
    if alpha.get("action") != dict(kind="equip", item=info["itemUid"], target=info["targetUid"]):
        return None
    for snapshot in (view, live.observed):
        match, seat = snapshot["match"], snapshot["self"]
        shop = seat["shop"]
        if (snapshot["config"].get("modeId") != mode or match.get("stageId") != stage
                or type(match.get("round")) is not int or match["round"] != rnd
                or seat.get("bandId") not in (None, state.band_id) or seat.get("canReady") is not True
                or type(seat.get("deployCount")) is not int or seat["deployCount"] != deployed
                or seat.get("deployCap") != view["self"]["deployCap"]
                or any(shop.get(k) for k in ("rewardPhase", "rewardPending", "rewardOffer", "levelPreview"))):
            return None
    held = live.track.to_screen(include_overflow=True)["self"]
    if not all(held[k] == view["self"][k] for k in ("board", "hand", "temp")):
        return None
    return info


def consider(live, seconds, base, *, boss, deployed):
    """Return (source, reserve) only for a new direct Ready decision."""
    if (live.command.get("name") != "equip" or not deployed or seconds <= base
            or live.model_state["self"].get("canReady") is not True):
        return None
    floor = live.clock.layout_reserve(0, boss=boss)
    scan = round(live.clock.recovery_reserve(boss=boss) - floor, 1)
    extended = round(base + scan, 1)
    own = live.model_state["self"]
    try:
        if seconds > extended and not any(isinstance(p, dict) and p.get("id") == MIMIC_ITEM
                                          for p in own.get("temp") or ()):
            return None
        info = _verified(live, deployed)
        if not info or base < round(floor + _AWARDS["costs"][info["kind"]], 1):
            return None
        if seconds <= extended:
            source, reason, budget = "clock", "fullHandScan", extended
        elif live.track._handslot("chess") == -1 and mimic_unavailable(live.gd, own, info):
            source, reason, budget = SOURCE, "mimicUnavailable", base
        else:
            return None
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        return None
    state = live.state
    if getattr(live, "_ready_attempt", None) == (state.game, state.round):
        raise RuntimeError("本轮已请求就绪，未重复提交")
    detail = dict(info, baseSec=base, scanSec=scan, reserveSec=budget, leftSec=round(seconds, 3),
                  reason=reason, status="pending")
    live.row["handGuard"] = detail
    live._hand_guard = dict(game=state.game, round=state.round, mode=state.mode_id, stage=state.stage_id,
                            commandId=live.row["commandId"], source=source, proposed=live.command.copy(),
                            detail=detail.copy())
    return source, budget


def check_once(live):
    """Do not infer another command while the Ready receipt is unresolved."""
    mark = getattr(live, "_hand_guard", None)
    if mark and (mark["game"] != live.state.game or mark["round"] >= live.state.round):
        raise RuntimeError("本轮已触发满手牌就绪保护，未重复操作")


def observe(live, row):
    mark = getattr(live, "_hand_guard", None)
    if not mark or mark["detail"]["status"] != "pending":
        return
    if row.get("decision") in ("ready unverified", "prep recovery", "stop", "match end"):
        mark["detail"]["status"] = "unverified"
        row["interruptedHandGuard"] = dict(mark["detail"], commandId=mark["commandId"])
        return
    if row.get("commandId") != mark["commandId"] or "result" not in row:
        return
    state = live.state
    ok = (row.get("decision") == "prep" and row.get("decisionSource") == mark["source"]
          and row.get("command") == {"name": "ready"} and row.get("proposedCommand") == mark["proposed"]
          and row.get("handGuard") == mark["detail"] and row.get("reserveSec") == mark["detail"]["reserveSec"]
          and state.game == mark["game"] and state.round == row.get("round") == mark["round"]
          and state.mode_id == mark["mode"] and state.stage_id == mark["stage"]
          and getattr(live, "_ready_attempt", None) == (mark["game"], mark["round"])
          and _ready_proof(row.get("result"), mark))
    mark["detail"]["status"] = "confirmed" if ok else "unverified"
    row["handGuard"] = mark["detail"].copy()
