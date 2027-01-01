"""A beacon consumes its carrier. Rank only known unequipped, non-core hand cards."""
from desktop_core_guard import JOINT_STYLES, STYLES, _variant

ITEM = "chess_item_5_02_e_a"


def present(view):
    return any(isinstance(card, dict) and card.get("id") == ITEM
               for card in ((view.get("self") or {}).get("temp") or [])[:5])


def protected_sales(live, view):
    """Do not turn a forbidden beacon transfer into a sale of that same last hand core."""
    if live is None or not present(view):
        return []
    own = view["self"]
    try:
        chess, core = live.gd.raw["chess"], live.style["core"]
        if not core or live.style["status"] != "rules":
            return []
        protected = []
        for card in own["hand"]:
            if not card or card.get("kind") != "chess" or chess.get(card["id"], {}).get("name") not in core:
                continue
            rank = _variant(chess, card)
            conflicts = getattr(live, "core_conflicts", None) or {}
            if (rank and card["uid"] not in conflicts and any(
                    other and other.get("uid") != card["uid"] and other.get("uid") not in conflicts
                    and (spare := _variant(chess, other)) and rank[0] == spare[0] and spare[1] >= rank[1]
                    for other in own["hand"] + own["board"])):
                continue
            protected.append(card["uid"])
        return protected
    except (AttributeError, KeyError, TypeError):
        return [p["uid"] for p in own["hand"] if isinstance(p, dict) and p.get("kind") == "chess"]


def targets(live, view):
    """Use the same authoritative roster before scoring and before the physical drag."""
    try:
        style = live.style
        state, own, match = live.state, view["self"], view["match"]
        hand, board, rack = own["hand"], own["board"], own["temp"]
        if (live.req["mode"] != "joint" or not state.mode_id.startswith("mode_multi_")
                or view["config"]["modeId"] != state.mode_id or type(state.round) is not int
                or type(match["round"]) is not int or match["round"] != state.round
                or state.round in (live.gd.boss_round, live.gd.hidden_round)
                or not state.stage_id or match["stageId"] != state.stage_id
                or state.holdings_round != state.round or state.prep_round != state.round
                or state.dirty_areas or state.reconnecting or state.pending_equipment_reward is not None
                or getattr(live, "core_conflicts", None) or style["status"] != "rules"
                or style["id"] not in STYLES | JOINT_STYLES or not style["core"]
                or own.get("canReady") is not True or type(own.get("deployCount")) is not int
                or own["deployCount"] <= 0 or own["deployCount"] != live.track.deployed_chess_count()
                or not all(isinstance(a, list) for a in (hand, board, rack))
                or len(hand) != 10 or len(rack) != 5 or not present(view)):
            return []
        held = live.track.to_screen(include_overflow=True)["self"]
        if any(held[k] != own[k] for k in ("hand", "board", "temp")):
            return []
        uids = [p["uid"] for p in hand + board + rack if p is not None]
        if any(type(uid) is not int or uid <= 0 for uid in uids) or len(set(uids)) != len(uids):
            return []
        chess = live.gd.raw["chess"]
        allowed = []
        for card in hand:
            if not card or card.get("items") != []:
                continue
            variant = _variant(chess, card)
            rec = chess.get(card["id"], {})
            if (variant and not variant[1] and rec.get("isDiy") is False and rec.get("chessType") in ("NORMAL", "PRESET")
                    and rec.get("name") and rec["name"] not in style["core"]):
                allowed.append(card["uid"])
        return allowed
    except (AttributeError, KeyError, TypeError, IndexError, ValueError):
        return []


def permitted(live, probe, hand_slot):
    """The native hand identity check is still mandatory on this exact frame."""
    e = getattr(live, "_equipment", None)
    if getattr(probe, "item_name", None) != "信标" and getattr(
            getattr(e, "execution", None), "effect", None) != "equip_tier_recr_gift":
        return True
    if (e is None or type(hand_slot) is not int or not 0 <= hand_slot < 10
            or e.target.get("area") != "hand" or e.target.get("idx") != hand_slot
            or e.piece.uid not in targets(live, live.model_state)):
        return False
    loc = live.track._loc_by_uid(e.item)
    return (loc is not None and loc["area"] == "temp" and loc["idx"] == e.slot
            and loc["piece"].id == ITEM and loc["piece"].kind == "item"
            and e.execution.effect == "equip_tier_recr_gift")
