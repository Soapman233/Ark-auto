"""Keep an affordable first deployment in the current AlphaArk candidate list.

A local timeout can narrow the model's choices. It never authorizes a gesture.
The board and source still have to pass the normal live deployment checks.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from math import isfinite, ceil
from time import perf_counter

from desktop_clock import _COLD, _WINDOW, _award_class, _buy_class, _estimate
from desktop_resolution import JointClock

STANDARD = "mode_multi_funny"
JOINT_MODES = (STANDARD, "mode_multi_normal", "mode_multi_hard", "mode_multi_abyss")
# Add the cost of the first hand-to-empty placement to the optional action.
# Each is a cold floor. Reserve Ready only once (see JointClock.reserve).
MOVE_MS = {"adb": 4500, "pc": 5200}
READY_MS = 12000
ACTION_MS = {k: round(_COLD[k] * 1000) for k in ("buy", "refresh", "equip")}
BUY_MS = ACTION_MS["buy"] + READY_MS  # v0.5.1 archives
_window = ContextVar("first_deployment", default=None)


@dataclass(frozen=True)
class _Opening:
    sc: object
    mode: str
    rnd: int
    stage: str
    band: str
    device: str
    deadline: float
    live: object


def _valid_round(rnd):
    return type(rnd) is int and 1 <= rnd <= 3


def _context(live):
    st = getattr(live, "state", None)
    mode = getattr(st, "mode_id", None)
    if (getattr(getattr(live, "a", None), "multi", False) is not True
            or not _valid_round(getattr(st, "round", None))
            or mode not in JOINT_MODES or getattr(live, "clock", None) is None):
        return None
    req = getattr(live, "req", None) or {}
    # Only a standard briefing can be armed before its mode is read.
    if (req.get("mode") != "joint" or req.get("finishLayoutOnly")
            or req.get("modeId") != mode and not (mode == STANDARD and req.get("modeId") in ("", None))
            or mode != STANDARD and req.get("start") not in (None, "", "attach")):
        return None
    pc = getattr(live.clock, "pc", None)
    if type(pc) is not bool:
        return None
    device = "pc" if pc else "adb"
    guard_pc = getattr(getattr(live, "guard", None), "pc", None)
    if req.get("device", device) != device or (type(guard_pc) is bool and guard_pc != pc):
        return None
    if mode != STANDARD and (guard_pc is not pc or req.get("device") != device):
        return None
    # Older replay snapshots can omit pending-operation or ledger fields.
    # Absence does not prove they were clear when the frame was captured.
    if (getattr(live, "sc", None) is None
            or not all(hasattr(st, name) for name in ("prep_round", "clock_round", "holdings_round",
                       "pending_action", "dirty_areas", "end_round", "reconnecting",
                       "shop_level_uncertain", "stage_id", "band_id"))):
        return None
    observed = getattr(live, "observed", {}) or {}
    seen = (observed.get("self") or {}).get("deployCount")
    if (not getattr(live, "_shop_open", False) or live.facts.get("screen") != "preparation"
            or any(live.facts.get(k) for k in ("rewardVisible","rewardPending","equipmentReward","levelPreview",
                                               "ending","upgradePending","mimic"))
            or type(seen) is not int or seen != 0
            or (observed.get("config") or {}).get("modeId") != mode
            or getattr(getattr(live, "gd", None), "mode_id", mode) != mode
            or st.round != st.prep_round or st.round != st.clock_round or st.round != st.holdings_round
            or st.reconnecting or st.pending_action or st.dirty_areas or st.end_round is not None
            or st.shop_level_uncertain or not st.stage_id or not st.band_id
            or req.get("stageId") not in ("", None, st.stage_id)
            or req.get("commander") not in ("", None, st.band_id)
            or live.track.deployed_chess_count() or not any(live.track.hand)):
        return None
    if getattr(live, "_uncertain_attach_round", None) == st.round:
        raise RuntimeError("空场整备倒计时未确认，请重新读取本局")
    deadline = live.prep_deadline()
    if type(deadline) in (int, float) and isfinite(deadline):
        return _Opening(live.sc, mode, st.round, st.stage_id, st.band_id, device, deadline, live)


@contextmanager
def decision(live):
    token = _window.set(_context(live))
    try:
        yield
    finally:
        _window.reset(token)


def _eligible(state):
    own, match = state["self"], state["match"]
    if (state["config"]["modeId"] not in JOINT_MODES or not _valid_round(match["round"])
            or not match["stageId"] or not own["bandId"] or own["deployField"] != "normal"
            or type(own["deployCount"]) is not int or own["deployCount"] != 0 or own["board"] != []
            or own["canReady"] is not True or type(own["deployCap"]) is not int
            or not 0 < own["deployCap"] <= 12 or not own["deployTiles"]
            or own["shop"]["rewardPhase"] is not False or own["shop"].get("rewardOffer") or own["shop"].get("rewardPending")
            or type(own["funds"]) is not int or own["funds"] <= 0 or len(own["hand"]) != 10):
        return False
    cards = [card for card in own["hand"] if card is not None]
    return bool(cards and all(card["kind"] == "chess" and card["id"] and type(card["uid"]) is int
                              and card["uid"] > 0 for card in cards)
                and len({card["uid"] for card in cards}) == len(cards))


def remaining_ms(sc, state):
    window = _window.get()
    if not window or window.sc is not sc:
        return None
    if (state.get("config") or {}).get("modeId") != window.mode or _context(window.live) != window:
        raise RuntimeError("首部署与当前模式、设备或倒计时不一致")
    left = ceil((window.deadline - perf_counter()) * 1000)
    if not _eligible(state):
        return None
    if (window.rnd, window.stage, window.band) != (state["match"]["round"], state["match"]["stageId"], state["self"]["bandId"]):
        raise RuntimeError("首部署与当前整备信息不一致")
    if left <= 5000:
        raise RuntimeError("首部署剩余时间不足，已停止额外整备操作，请手动接管")
    if left <= BUY_MS + MOVE_MS[window.device]:
        return left
    # A merge or a slow previous action may have a higher cutoff than an
    # ordinary purchase. Do not apply that extra cost to unrelated slots.
    for proof in _extra_costs(state, window, left).values():
        if left <= proof["reserveMs"] + proof["moveMs"]:
            return left


def _paid_refresh(own):
    shop = own["shop"]
    price, free = shop.get("refreshPrice"), shop.get("freeRefreshes")
    return (type(price) is int and 0 < price <= own["funds"]
            and (free is None or type(free) is int and free == 0)
            and shop.get("frozen") is False)


def _ordinary_items(state):
    own = state["self"]
    rack = own.get("temp")
    if not isinstance(rack, list) or len(rack) != 5:
        return []
    # Reward, mimic, grant and dice items have dedicated controllers.
    return [p["uid"] for p in rack if isinstance(p,dict) and p.get("kind") == "item"
            and isinstance(p.get("id"), str) and p["id"].startswith("chess_item_")
            and type(p.get("uid")) is int and p["uid"] > 0
            and _award_class("equip", {"itemUid":p["uid"]}, state) == "equip"]


def _budget(state, device):
    limits = {k: READY_MS + cost + MOVE_MS[device] for k, cost in ACTION_MS.items()}
    if not _paid_refresh(state["self"]):
        del limits["refresh"]
    return dict(modeId=state["config"]["modeId"], device=device, limits=limits, itemUids=_ordinary_items(state))


def _sample_ms(clock, key, rnd, left):
    # Preview the pending interval without advancing the real receipt clock.
    samples = [ceil(sec*1000 - 1e-6) for sec in clock._samples.get(key, ())]
    prior = clock._pending
    if prior and prior[:2] == (rnd, key):
        elapsed = ceil(prior[2]*1000 - 1e-6) - left
        if elapsed > 0:
            samples.append(min(30000, elapsed))
    return samples[-_WINDOW:]


def _timing(state, device, track, kind, idx, samples, moves):
    for values in (samples, moves):
        if (not isinstance(values, list) or len(values) > _WINDOW
                or any(type(ms) is not int or not 0 < ms <= 30000 for ms in values)):
            raise ValueError("首部署耗时记录无效")
    clock = JointClock(pc=device=="pc")
    clock._samples[kind].extend(ms / 1000 for ms in samples)
    reserve = (clock.buy_reserve(idx, state, boss=False, track=track) if idx is not None
               else clock._reserve_for(kind, False))
    move = max(MOVE_MS[device], round(_estimate([ms / 1000 for ms in moves], _COLD["move"])*1000))
    return dict(category=kind,reserveMs=round(reserve*1000),moveMs=move,
                actionSamplesMs=samples,moveSamplesMs=moves)


def _extra_costs(state, window, left):
    clock, track = window.live.clock, window.live.track
    moves = _sample_ms(clock, "move", window.rnd, left)
    costs = {}

    def add(kind, idx=None):
        samples = _sample_ms(clock, kind, window.rnd, left)
        if kind=="buy" and not moves and not samples:
            return
        proof = _timing(state, window.device, track, kind, idx, samples, moves)
        action = "buy" if idx is not None else kind
        floor = READY_MS + ACTION_MS[action] + MOVE_MS[window.device]
        if proof["reserveMs"] + proof["moveMs"] > floor:
            costs["buy:"+str(idx) if idx is not None else kind] = proof

    for i, slot in enumerate(state["self"]["shop"]["slots"]):
        if not isinstance(slot,dict) or slot.get("sold") is not False:
            continue
        category = _buy_class(i, state, track)
        if category:
            add(category,i)
    if _paid_refresh(state["self"]):
        add("refresh")
    if _ordinary_items(state):
        add("equip")
    return costs


def budget(state):
    window = _window.get()
    plan = _budget(state, window.device)
    left = ceil((window.deadline - perf_counter())*1000)
    timing = _extra_costs(state,window,left)
    if timing:
        plan["timings"] = timing
    return plan


def _key(original):
    return "buy:"+str(original["idx"]) if original["kind"]=="buy" else original["kind"]


def _limit(original, plan):
    proof = plan.get("timings",{}).get(_key(original))
    if proof:
        return proof["reserveMs"] + proof["moveMs"]
    return plan["limits"].get(original["kind"],0)


def _recorded_timing(state, original, device, proof):
    # Only offline audits reconstruct the ledger. Live checks instead require
    # an exact match to the budget sent for the selected slot or action.
    kind, idx, track = original["kind"], None, None
    if kind=="buy":
        from harness.catalog import load, NEWSIM_CATALOG
        from harness.core.track import Track
        track = Track(load(NEWSIM_CATALOG).for_mode(state["config"]["modeId"]),legacy_equip_snapshot=False)
        track.calibrate(state)
        idx = original["idx"]
        kind = _buy_class(idx,state,track)
        if not kind:
            raise ValueError("首部署前购卡类型不明")
    return _timing(state,device,track,kind,idx,proof["actionSamplesMs"],proof["moveSamplesMs"])


def _due(original, left, plan):
    kind = original.get("kind")
    if kind == "equip" and original.get("item") not in plan["itemUids"]:
        return False
    return kind in plan["limits"] and 5000 < left <= _limit(original,plan)


def _original_ok(original, own, plan):
    kind = original["kind"]
    if kind == "refresh":
        return original == {"kind":"refresh"} and _paid_refresh(own)
    if kind == "equip":
        return (set(original) == {"kind","item","target"} and type(original["item"]) is int
                and original["item"] in plan["itemUids"] and type(original["target"]) is int
                and any(p and p["uid"] == original["target"] for p in own["hand"]))
    if (kind != "buy" or set(original) != {"kind","idx"} or type(original["idx"]) is not int
            or not 0 <= original["idx"] < len(own["shop"]["slots"])):
        return False
    slot = own["shop"]["slots"][original["idx"]]
    return (slot["sold"] is False and slot["id"] and type(slot["price"]) is int
            and 0 < slot["price"] <= own["funds"])


def valid_result(state, result, left, plan=None):
    """Check the selected hand UID, destination, original action and scores."""
    try:
        if "openingGuard" not in result:
            return left is None or (not _due(result["action"], left, plan) if plan is not None
                                    else result["action"]["kind"] != "buy")
        g, chosen, own = result["openingGuard"], result["action"], state["self"]
        if (result["ok"] is not True or "candidateGuard" in result or not _eligible(state)
                or type(left) is not int or type(g["leftMs"]) is not int
                or g["leftMs"] != left or left <= 5000):
            return False
        original, dst = g["original"], chosen["to"]
        # Before v0.5.4 only standard produced these records. Never reinterpret
        # an unbound receipt as a different mode or accept it for live calls.
        mode = state["config"]["modeId"]
        if g.get("modeId") != mode and not (plan is None and mode == STANDARD and "modeId" not in g):
            return False
        if plan is None and "device" not in g and "budgetMs" not in g:
            # A v0.5.1 proof only supports the original purchase cutoff.
            if mode != STANDARD or "modeId" in g or original["kind"] != "buy" or left > BUY_MS:
                return False
        else:
            expected = _budget(state, g["device"])
            if plan is not None:
                if {k:v for k,v in plan.items() if k!="timings"} != expected:
                    return False
                expected = plan
            elif "timing" in g and "modeId" in g:
                proof = _recorded_timing(state,original,g["device"],g["timing"])
                if proof["reserveMs"]+proof["moveMs"] <= expected["limits"][original["kind"]]:
                    return False
                expected["timings"] = {_key(original):proof}
            basis = expected.get("timings",{}).get(_key(original))
            if (g.get("timing") != basis or not _due(original, left, expected)
                    or type(g["budgetMs"]) is not int or g["budgetMs"] != _limit(original,expected)):
                return False
            plan = expected
        if not _original_ok(original, own, plan):
            return False
        n, a, b, choices = result["count"], g["originalIndex"], g["selectedIndex"], g["fieldCount"]
        top, prob = g["originalProbability"], result["probability"]
        return (chosen["kind"] == "field"
                and type(chosen["uid"]) is int and any(c and c["uid"] == chosen["uid"] for c in own["hand"])
                and dst["area"] == "board" and type(dst["row"]) is int and type(dst["col"]) is int
                and ("%d,%d" % (dst["row"], dst["col"])) in own["deployTiles"]
                and all(type(i) is int for i in (a,b,n,choices))
                and 0 <= a < n and 0 <= b < n and a != b and 0 < choices < n
                and choices <= sum(c is not None for c in own["hand"])
                and all(type(v) in (int,float) and isfinite(v) for v in (top, prob))
                and 0 <= prob <= top <= 1 and top + prob <= 1 + 1e-9
                and (n-choices)*top + choices*prob >= 1 - 1e-9)
    except (TypeError, KeyError, IndexError, AttributeError, OverflowError, ValueError, ImportError, OSError):
        return False


def valid_record(row):
    try:
        model = row["alphaArk"]
        left = model["openingGuard"]["leftMs"]
        act = model["action"]
        now = row["timeLeftSec"]
        return (row["decision"] == "prep" and row["state"]["match"]["round"] == row["round"]
                and row.get("commandId") and not row.get("decisionSource")
                and type(now) in (float, int) and 5 <= now <= left/1000 + .006
                and row["command"] == dict(name="move",uid=act["uid"],to=act["to"],dir="RIGHT")
                and row["actionId"] == 200 and valid_result(row["state"], model, left))
    except (TypeError, KeyError, AttributeError, OverflowError):
        return False
