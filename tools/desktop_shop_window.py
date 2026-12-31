"""Reprice the remaining preparation window when a board move hid the shop.

Prep.OpenForCommand is the last data-only routing point before Prep.Dispatch.
It may still choose Prep.Ready without starting a transaction. Never issue a
click here. Both normal Ready reads, the real input and its receipt are required.
"""
from copy import deepcopy
from math import isfinite
from time import perf_counter

OPTIONAL = frozenset(("buy", "refresh", "level", "freeze", "equip", "destroy",
                      "g.buy", "g.refresh", "g.levelUp", "g.freeze", "g.equip", "g.destroy"))


def _number(n):
    return type(n) in (int, float) and isfinite(n) and n > 0


def valid_window(row, limit):
    """Check the two clock readings without treating a routing decision as input."""
    timing = row.get("shopOpenClock")
    if not isinstance(timing, dict) or row.get("decision") != "prep":
        return False
    before, after = timing.get("beforeSec"), timing.get("afterSec")
    elapsed, reserve = timing.get("elapsedMs"), timing.get("reserveSec")
    left = row.get("timeLeftSec")
    cmd = row.get("command")
    if (not all(_number(n) for n in (before, after, reserve, left, row.get("reserveSec")))
            or type(elapsed) is not int or elapsed < 0 or reserve != row["reserveSec"]
            or not isinstance(cmd, dict) or before > (limit or 215) or after < 5
            or after > before or after + elapsed / 1000 > before + .002):
        return False
    if cmd == {"name":"ready"}:
        cmd = row.get("proposedCommand")
        if row.get("decisionSource") != "clock" or after > reserve or abs(left-after) > .001:
            return False
    elif row.get("decisionSource") == "clock" or before > left + .006 or after < reserve:
        return False
    # Equality is possible for either route after rounding to milliseconds.
    return isinstance(cmd, dict) and isinstance(cmd.get("name"), str) and cmd["name"] in OPTIONAL


def _session(live, *, opening=True):
    from desktop_prep_link import _identity
    from desktop_resolution import ensure_clear
    key = _identity(live)
    state, row = live.state, live.row
    if (not state.stage_id or live.facts.get("screen") != "preparation"
            or (opening and live.facts.get("previous") != "Prep.BoardNext") or live.facts.get("limit")
            or live.facts.get("command") != live.command["name"]
            or row.get("decision") != "prep" or row.get("command") != live.command or "result" in row
            or type(row.get("round")) is not int or row["round"] != state.round
            or not isinstance(row.get("commandId"),str) or not row["commandId"]
            or row.get("actionId") != getattr(live, "action", None) or row.get("clockUnverified")
            or state.prep_round != state.round or state.holdings_round != state.round or state.dirty_areas
            or getattr(live, "_ready_attempt", None) == (state.game, state.round)
            or getattr(live, "_shop_rescan", None) is not None
            or getattr(live, "stop_event", None) is not None and live.stop_event.is_set()
            or any(getattr(state, name, None) is not None for name in (
                "pending_action", "pending_opening", "pending_upgrade_round", "end_round",
                "pending_equipment_reward", "pending_mimic_recruit", "layout_step", "layout_before"))
            or any(live.facts.get(k) for k in ("rewardVisible", "rewardPending", "equipmentReward", "ending"))):
        raise RuntimeError("商店指令与本轮整备不符，未执行交易")
    ensure_clear(live)
    for view in (live.model_state, live.observed, row.get("state")):
        match = (view or {}).get("match") or {}
        if ((view or {}).get("config", {}).get("modeId") != state.mode_id
                or type(match.get("round")) is not int or match["round"] != state.round
                or match.get("stageId") != state.stage_id
                or any(((view.get("self") or {}).get("shop") or {}).get(k) for k in (
                    "rewardOffer", "rewardPending", "rewardPhase", "levelPreview"))):
            raise RuntimeError("商店画面与本轮决策不符，未执行交易")
    return (key, state.stage_id, row["commandId"], getattr(state,"actions",None),
            getattr(live, "_desktop_ready_epoch", 0), row.get("actionId"))


def _claim(live, name):
    seen = getattr(live, name, None)
    if seen is None:
        seen = set()
        setattr(live, name, seen)
    token = live.row["commandId"]
    if token in seen:
        raise RuntimeError("商店指令已经处理，不再重复执行")
    seen.add(token)


def dispatch(live, operation):
    """Last check before the native branch writes its pending device action.

    At this boundary changing Buy/Refresh into Ready would continue through
    the wrong native graph. Fail closed without recording a shop receipt.
    """
    from desktop_shop_debit import require_clear
    require_clear(live)
    if getattr(live,"clock",None) is None:
        return
    row = live.row
    if row.get("decision") == "target" and operation == "equip":
        return
    live.guard.check()
    key = _session(live, opening=False)
    _claim(live, "_desktop_shop_submitted")
    cmd = live.command["name"]
    if cmd not in (operation, "g.levelUp" if operation=="level" else "g."+operation):
        raise RuntimeError("当前商店指令已变化，未执行交易")
    deadline, reserve = live.prep_deadline(), row.get("reserveSec")
    budget = row.get("timeLeftSec")
    if not all(_number(v) for v in (deadline,reserve,budget)):
        raise RuntimeError("本轮商店指令缺少有效时限，未执行交易")
    if (live.facts.get("previous") == "Prep.BoardNext" or "shopOpenClock" in row
            or row["commandId"] in getattr(live, "_desktop_shop_opened", ())):
        proof = getattr(live,"_desktop_open_proof",None)
        if (not proof or proof[0] is not row or proof[1] != key or proof[2] != live.command
                or proof[3] != row.get("shopOpenClock") or deadline > proof[4]
                or not valid_window(row,key[0][3])
                or live.facts.get("phaseNode") not in ("Scene.RackVisible","Scene.OpenRack")):
            raise RuntimeError("未找到当前指令的开店记录，未执行交易")
    left = deadline - perf_counter()
    # On an empty board there is no Ready route. Its first-field policy has
    # a separate budget. Never turn that exception into a last-second click.
    empty = (live.track.deployed_chess_count() == 0 and
             all((v.get("self") or {}).get("deployCount") == 0 for v in (live.observed,live.model_state)))
    if not 5 < left <= min(key[0][3], budget + .006) or left <= reserve and not empty:
        raise RuntimeError("商店分派时整备余量不足或计时失效，未执行交易，请手动接管")


def _ready_allowed(live):
    state = live.state
    if (getattr(live, "_ready_attempt", None) == (state.game, state.round)
            or getattr(live, "facing_pending", False) or state.dirty_areas
            or state.prep_round != state.round or state.holdings_round != state.round
            or any(getattr(state, name, None) is not None for name in (
                "pending_action", "pending_opening", "pending_upgrade_round",
                "pending_equipment_reward", "pending_mimic_recruit", "end_round"))
            or any(live.facts.get(k) for k in ("rewardVisible", "rewardPending", "equipmentReward", "ending"))):
        return False
    count = live.track.deployed_chess_count()
    if type(count) is not int or count <= 0:
        return False
    for view in (live.model_state, live.observed):
        own = view.get("self") or {}
        match = view.get("match") or {}
        cap = own.get("deployCap")
        if ((view.get("config") or {}).get("modeId") != state.mode_id
                or type(match.get("round")) is not int or match["round"] != state.round
                or match.get("stageId") != state.stage_id or own.get("canReady") is not True
                or type(own.get("deployCount")) is not int or own["deployCount"] != count
                or type(cap) is not int or not count <= cap <= 12 or cap != live.model_state["self"]["deployCap"]
                or any((own.get("shop") or {}).get(k) for k in (
                    "rewardOffer", "rewardPending", "rewardPhase", "levelPreview"))):
            return False
    return True


def expand(live, enter, entry):
    # Only the optional action chosen directly by Prep.Decide has this
    # reserve. A follow-up target selection has its own command and clock.
    if (live.facts.get("command") not in OPTIONAL or live.row.get("decision") != "prep"):
        return enter(entry)
    live.guard.check()
    key, row, intent = _session(live), live.row, deepcopy(live.command)
    _claim(live, "_desktop_shop_opened")
    live._desktop_open_proof = None
    reserve = row.get("reserveSec")
    deadline = live.prep_deadline()
    started = perf_counter()
    if (not _number(deadline) or not _number(reserve) or not _number(row.get("timeLeftSec"))
            or not 5 < deadline - started <= min(key[0][3], row["timeLeftSec"] + .006)):
        raise RuntimeError("开店前无法核实本轮余量，未执行交易，请手动检查就绪")
    result = enter(entry)
    live.guard.check()
    if live.facts.get("phaseNode") == "Scene.LeftPreparation":
        # Let the native SceneChanged route yield without authorizing input.
        return result
    if (live.facts.get("phaseNode") not in ("Scene.RackVisible", "Scene.OpenRack")
            or live.row is not row or live.command != intent or key != _session(live)
            or row.get("reserveSec") != reserve):
        raise RuntimeError("开店后对局、指令或画面不符，未执行交易")
    current = live.prep_deadline()
    if not _number(current) or current > deadline:
        raise RuntimeError("开店后整备时间异常，未执行交易")
    finished = perf_counter()
    left = current - finished
    row["shopOpenClock"] = dict(beforeSec=round(deadline-started, 3), afterSec=round(left, 3),
                                elapsedMs=round((finished-started)*1000), reserveSec=reserve)
    if left > reserve:
        live._desktop_open_proof = (row,key,intent,deepcopy(row["shopOpenClock"]),current)
        return result
    if left <= 5 or not _ready_allowed(live):
        raise RuntimeError("开店后余量不足或部署未核实，未执行交易，请手动检查就绪")
    from desktop_resolution import ensure_clear
    ensure_clear(live)
    live.guard.check()
    live.clock.clear_pending()
    # Do not count the skipped action as a transaction or timing sample.
    row["timeLeftSec"] = round(left, 3)
    if "economyClock" in row:
        row["economyClock"]["decision"] = "ready"
    live.replace_command("clock", {"name": "ready"}, None, "ready")
    return result
