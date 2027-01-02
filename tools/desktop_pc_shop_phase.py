"""Read-only fallback for one unselected, expanded PC joint shop frame.

Both the grey reward and the blue ordinary skin can say 冻结. This check
never resolves an existing native phase, a popup, or a purchase receipt.
"""
from hashlib import sha256
import json
from types import SimpleNamespace

from desktop_rack_pc import _blocked, _button
import desktop_shop_gate as gate

_MODE = "mode_multi_abyss"
_CENTERS = {(312, 628), (455, 625), (458, 628), (601, 625), (604, 628),
            (747, 625), (749, 628), (893, 625), (895, 628), (1037, 625), (1041, 628)}
_VETO = ("Multi.Spectating", "Screen.ReturnToDecision", "Battle.CancelReadyText")
_WIDE = [0, 630, 540, 71]
_WIDE_CONFIG = "63a5f1d14bd3d875bc7f088afa4b25576ba732267d080477d25b7f4fd77b995e"


def _wide_profile(ctx):
    """Pin all 24 actual nodes, including the tier-I task's wider confirmation ROI."""
    found = {}

    def read(key):
        node = ctx.get_node_data(key)
        found[key] = {k: node[k] for k in ("enabled", "inverse", "recognition")}
        return node

    # Follow exactly the same references as the normal PC signature. Neither
    # the context nor a recognition parameter is changed during the traversal.
    gate.active(SimpleNamespace(get_node_data=read), pc=True)
    raw = json.dumps(found, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    if len(found) == 24 and sha256(raw).hexdigest() == _WIDE_CONFIG:
        return found
    return None


def _free_order(live, order, phase):
    from desktop_shop_level import Upgrade
    if (type(order) is not Upgrade or order._shop_owner is not live or order.blue is not True
            or order.device != "pc" or order.index != 2 or order.turn[5] != 1
            or type(order.price) is not int or order.price != 0 or type(phase) is not int
            or phase not in (0, 1) or type(order.phase) is not int or order.phase != phase
            or getattr(live, "_level_ticket", None) is not (order if phase else None)
            or getattr(live, "_level_order", None) is not order):
        return False
    order.check()
    return True


def _detail_misses(result, cfg):
    """The first two misses and the last AND supply all three detail checks."""
    try:
        nodes = gate.children(result)
        keys = cfg[gate.O]["recognition"]["param"]["any_of"]
        raw = result.raw_detail
        if (result.name != gate.O or str(result.algorithm) != "Or" or result.hit is not False
                or result.box is not None or type(result.reco_id) is not int or result.reco_id <= 0
                or len(nodes) != len(keys) or len(raw) != len(nodes)):
            return False
        for key, row, child in zip(keys, raw, nodes):
            name = key if isinstance(key, str) else "And"
            if (child.hit is not False or child.box is not None or row["box"] is not None
                    or not child.name == row["name"] == name
                    or not child.reco_id == row["reco_id"] > 0
                    or str(child.algorithm) != row["algorithm"]):
                return False
        # Require the full miss of Expanded AND ConfirmLevelText, not an
        # early exit on Expanded. The wider PC crop is checked separately.
        pair = gate.children(nodes[-1])
        return (len(pair) == 2 and pair[0].name == gate.E and pair[0].hit is True
                and pair[1].name == gate.C and pair[1].hit is False
                and gate.complete(nodes[0], keys[0], cfg) and gate.complete(nodes[1], keys[1], cfg)
                and gate.complete(nodes[-1], keys[-1], cfg))
    except gate.ERRORS:
        return False


def _scope(frame, live=None):
    """Only a fresh native obstruction on the pinned PC pipeline can supply misses."""
    try:
        from harness.screen.native import Frame
        if type(frame) is not Frame:
            return None
        ctx, memo = frame.context, frame._ladder_vision
        if (any(k in frame.results or k in memo.nested for k in (gate.D, gate.O))
                or not memo.matches(frame)):
            return None
        job, resource = ctx.get_task_job().job_id, ctx.tasker.resource.hash
        if type(job) is not int or job <= 0 or not resource:
            return None
        wide = None
        if frame.roi(gate.C) == _WIDE:
            order = getattr(live, "_level_order", None)
            phase = getattr(order, "phase", None)
            if not _free_order(live, order, phase):
                return None
            cfg = _wide_profile(ctx)
            confirm = frame.results.get(gate.C)
            if (not cfg or not gate.complete(confirm, gate.C, cfg) or confirm.hit is not False
                    or gate.C in memo.nested):
                return None
            wide = order, phase, confirm
        else:
            cfg = gate.active(ctx, pc=True)
        if cfg:
            return ctx, memo, job, resource, cfg, wide
    except (ImportError, *gate.ERRORS):
        return None


def _clear(frame, live=None):
    scope = _scope(frame, live)
    obstruction = frame.node(gate.O)
    if obstruction.hit is not False or frame.node("Screen.EnemyPanel").hit is not False:
        return False
    if scope:
        ctx, memo, job, resource, cfg, wide = scope
        if (frame.context is not ctx or frame._ladder_vision is not memo or not memo.matches(frame)
                or ctx.get_task_job().job_id != job or ctx.tasker.resource.hash != resource
                or (_wide_profile(ctx) if wide else gate.active(ctx, pc=True)) != cfg):
            return False
        if wide:
            order, phase, confirm = wide
            if (not _free_order(live, order, phase) or frame.roi(gate.C) != _WIDE
                    or frame.results.get(gate.C) is not confirm or gate.C in memo.nested
                    or not gate.complete(confirm, gate.C, cfg) or confirm.hit is not False):
                return False
        if (frame.results.get(gate.O) is obstruction and gate.D not in frame.results
                and gate.D not in memo.nested and _detail_misses(obstruction, cfg)):
            if wide and gate.children(gate.children(obstruction)[-1])[-1].raw_detail != confirm.raw_detail:
                return False
            return True
    return frame.node(gate.D).hit is False


def _session(live):
    state, reader = live.state, live.reader
    if (live.req.get("device") != "pc" or live.req.get("mode") != "joint" or live.req.get("modeId", _MODE) != _MODE
            or live.guard.pc is not True or state.mode_id != _MODE or reader.mode_id_hint != _MODE
            or getattr(state, "reconnecting", False) or getattr(reader, "reward_kind_hint", None) is not None
            or any(live.facts.get(k) for k in ("rewardVisible", "rewardPending", "rewardOffer", "rewardKind",
                                                "equipmentReward", "levelPreview", "ending"))
            or any(getattr(state, k, None) is not None
                   for k in ("pending_equipment_reward", "pending_mimic_recruit"))):
        return False
    pending = getattr(state, "pending_upgrade_round", None)
    ticket = getattr(live, "_level_ticket", None)
    if ticket is None:
        return pending is None and not getattr(state, "shop_level_uncertain", False)
    from desktop_shop_level import Upgrade
    if (type(ticket) is not Upgrade or ticket._shop_owner is not live or type(ticket.phase) is not int
            or type(state.shop_level) is not int or type(state.round) is not int):
        return False
    # The free tier-I action can skip the confirmation screen entirely.
    # Only inspect its frame. The caller must verify tier II and unchanged funds.
    if ticket.phase == 1:
        if (live._level_order is not ticket or type(ticket.price) is not int or ticket.price != 0
                or ticket.turn[5] != 1 or state.shop_level != 1 or pending is not None
                or state.shop_level_uncertain is not False):
            return False
        ticket.check()
        return True
    # The new tier has not yet been written to the ledger during read_shop.
    if (ticket.phase != 4 or type(pending) is not int or pending != state.round or pending != ticket.expected_round
            or state.shop_level_uncertain is not True or state.shop_level != ticket.turn[5]
            or reader.shop_level_hint is not None):
        return False
    ticket.check(posted=True)
    return True


def confirmed(live, frame) -> bool:
    """Confirm only the missing phase. The caller still checks the actual order and HUD."""
    try:
        reader, ticket = live.reader, getattr(live, "_level_ticket", None)
        if not _session(live):
            return False
        image = frame.image
        if (getattr(image, "shape", None) != (720, 1280, 3) or image.dtype.name != "uint8"
                or frame.roi("Screen.Funds") != [1192, 534, 30, 26]
                or frame.roi("Shop.FreezeText") != [1003, 463, 128, 44]
                or not _button(image) or _blocked(image)):
            return False
        # Raw nodes avoid recursing through a supplemented read_shop.
        if (frame.node("Shop.FreezeDisabledColor").hit is not False
                or frame.node("Shop.FreezeEnabledColor").hit is not False):
            return False
        labels = frame.rows("Shop.FreezeText")
        if (len(labels) != 1 or labels[0].text.strip() != "冻结" or not .95 <= labels[0].score <= 1
                or frame.hit("Shop.Expanded") is not True or frame.hit("Scene.RackVisible") is not True):
            return False
        from desktop_recovery import _joint_mode
        _joint_mode(frame, _MODE)
        if (any(frame.node(k).hit is not False for k in _VETO)
                or not _clear(frame, live) or frame.node("Equip.DragHint").hit is not False):
            return False
        # Include the rightmost tier-I PC upgrade at x=474.
        preview = _WIDE.copy()
        override = {} if frame.roi("Shop.ConfirmLevelText") == preview else dict(roi=preview)
        if frame.node("Shop.ConfirmLevelText", **override).hit is not False:
            return False
        from desktop_shop import _prompt_clear
        from harness.screen import shop
        layouts = reader.slots["shop"]["layouts"]
        if {tuple(p["center"]) for layout in layouts.values() for p in layout} != _CENTERS:
            return False
        order = SimpleNamespace(reader=reader, _shop_owner=live)
        return (_prompt_clear(shop, order, frame.context, image) and frame.image is image
                and live.reader is reader and getattr(live, "_level_ticket", None) is ticket and _session(live))
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, RuntimeError, OverflowError):
        return False
