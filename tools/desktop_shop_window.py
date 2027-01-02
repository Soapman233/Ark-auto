"""Recheck optional preparation commands before starting an input.

Reopening the shop and entering the equipment branch may consume the
reserve. Never issue a click here. Both normal Ready reads, the real
input and its receipt are required.
"""
from copy import deepcopy
from dataclasses import dataclass
from math import isfinite
from time import perf_counter

OPTIONAL = frozenset(("buy", "refresh", "level", "freeze", "equip", "destroy",
                      "g.buy", "g.refresh", "g.levelUp", "g.freeze", "g.equip", "g.destroy"))
EQUIP_CLOCK = "equip-clock"
_EQUIP_ACTION = 201  # harness.adapters.alpha.EQUIP, also checked during offline log review


def _number(n):
    return type(n) in (int, float) and isfinite(n) and n > 0


def install(resource):
    """Allow an unstarted Equip to return to the native Ready branch."""
    for op, following in (("equip", "Prep.Exit"), ("ready", "Live.BattleWait")):
        node = resource.get_node_data("Prep." + op.title()) or {}
        action, recog = node.get("action") or {}, node.get("recognition") or {}
        call, test = action.get("param") or {}, recog.get("param") or {}
        if (node.get("enabled") is not True or node.get("inverse") is not False
                or node.get("repeat") != 1 or node.get("on_error")
                or node.get("next") != [dict(name=following, anchor=False, jump_back=False)]
                or action.get("type") != "Custom" or call.get("custom_action") != "ArkLive"
                or call.get("custom_action_param") != [op] or recog.get("type") != "Custom"
                or test.get("custom_recognition") != "ArkLiveFact"
                or test.get("custom_recognition_param") != dict(command=[op, "g."+op])):
            return False
    # No new input node. Successful equipment use still exits. Only a
    # rewritten command matches Prep.Ready and continues into BattleWait.
    return resource.override_pipeline({"Prep.Equip": {"next": ["Prep.Ready", "Prep.Exit"]}})


def _binding(command, own):
    """Resolve two distinct UIDs without guessing either slot."""
    item, target = command.get("itemUid"), command.get("targetUid")
    if (not all(type(uid) is int and uid > 0 for uid in (item, target)) or item == target
            or command != dict(name="equip", itemUid=item, targetUid=target)):
        return None
    slots = {}
    for area in ("temp", "board", "hand"):
        pieces = own.get(area)
        if not isinstance(pieces, list):
            return None
        for index, piece in enumerate(pieces):
            if not isinstance(piece, dict) or piece.get("uid") not in (item, target):
                continue
            uid, ident = piece["uid"], piece.get("id")
            if (type(uid) is not int or uid in slots or not isinstance(ident, str) or not ident
                    or (uid == item and (area != "temp" or index >= 5 or piece.get("kind") != "item"))
                    or (uid == target and (area == "temp" or piece.get("kind") != "chess"))):
                return None
            slots[uid] = (ident, area, index)
    if len(slots) == 2:
        return dict(itemUid=item, itemId=slots[item][0], rackSlot=slots[item][2],
                    targetUid=target, targetId=slots[target][0], targetArea=slots[target][1])


def _proposal(live):
    row = live.row
    binding = _binding(live.command, row["state"]["self"])
    if (not binding or row.get("decisionSource") or "proposedCommand" in row
            or row.get("action") != "equip" or type(row.get("actionId")) is not int
            or row["actionId"] != _EQUIP_ACTION
            or (row.get("alphaArk") or {}).get("action") != dict(
                kind="equip", item=binding["itemUid"], target=binding["targetUid"])
            or any(_binding(live.command, view["self"]) != binding for view in
                   (live.observed, live.model_state, live.track.to_screen()))):
        return None
    return binding


@dataclass(frozen=True)
class _EquipBudget:
    row: dict
    state: object
    track: object
    clock: object
    deadline: float
    key: tuple
    binding: dict
    before: float
    reserve: float
    band: str


def remember_equip(live):
    """Bind just this prediction. A changed transaction cannot borrow its budget."""
    live._equip_budget = None
    if (getattr(live, "_equip_ready_route", False) is not True or live.command.get("name") != "equip"
            or live.row.get("decision") != "prep" or live.clock is None
            or "handGuard" in live.row or "economyClock" in live.row):
        return
    binding = _proposal(live)
    if binding:
        live._equip_budget = _EquipBudget(
            live.row, live.state, live.track, live.clock, live.prep_deadline(),
            _session(live, opening=False), binding, live.row.get("timeLeftSec"),
            live.row.get("reserveSec"), live.state.band_id)


def _late_equip(live, key, deadline, left):
    token = getattr(live, "_equip_budget", None)
    live._equip_budget = None
    row = live.row
    if (not token or live._equip_ready_route is not True or token.row is not row
            or token.state is not live.state or token.track is not live.track or token.clock is not live.clock
            or not _number(token.deadline) or deadline > token.deadline or token.key != key
            or token.before != row["timeLeftSec"] or token.reserve != row["reserveSec"]
            or not token.band or token.band != live.state.band_id
            or not 5 < left <= token.reserve < token.before <= key[0][3] or live.state.round in (14, 15)
            or any(k in row for k in ("equipmentClock", "handGuard", "economyClock"))
            or token.binding != _proposal(live)
            or any(getattr(live, k, None) is not None for k in ("_coupon_scan", "_desktop_equip_offer"))
            or not _ready_allowed(live)):
        return False
    live.guard.check()
    live.clock.clear_pending()
    row["equipmentClock"] = dict(token.binding, beforeSec=row["timeLeftSec"], afterSec=round(left, 3),
                                 reserveSec=row["reserveSec"], commandId=row["commandId"], round=row["round"])
    row["timeLeftSec"] = round(left, 3)
    live.replace_command(EQUIP_CLOCK, {"name": "ready"}, None, "ready")
    return True


def valid_equipment_window(row, limit):
    """Reconstruct the skipped equipment command separately from the Ready receipt."""
    from desktop_clock import PrepClock
    try:
        proof, command = row["equipmentClock"], row["proposedCommand"]
        before, left, reserve = proof["beforeSec"], row["timeLeftSec"], row["reserveSec"]
        state = row["state"]
        own = state["self"]
        binding = _binding(command, own)
        if (not binding or row.get("decisionSource") != EQUIP_CLOCK or row.get("decision") != "prep"
                or row["command"] != {"name": "ready"} or row["action"] != "ready"
                or row["actionId"] is not None or row["proposedAction"] != "equip"
                or type(row["proposedActionId"]) is not int or row["proposedActionId"] != _EQUIP_ACTION
                or own["canReady"] is not True
                or type(own["deployCount"]) is not int or own["deployCount"] <= 0
                or type(row["round"]) is not int or not 1 <= row["round"] <= 13
                or row["round"] != state["match"]["round"] or not row["commandId"]
                or row["alphaArk"]["action"] != dict(kind="equip", item=binding["itemUid"], target=binding["targetUid"])
                or any(k in row for k in ("handGuard", "economyClock", "rackGuard"))
                or not all(_number(v) for v in (before, left, reserve))
                or not 5 <= left <= reserve < before <= (limit or 215)
                or reserve < PrepClock().reserve(command, before, rnd=row["round"], boss=False, view=state)):
            return False
        expected = dict(binding, beforeSec=before, afterSec=left, reserveSec=reserve,
                        commandId=row["commandId"], round=row["round"])
        if proof != expected or any(type(proof[k]) is not type(v) for k, v in expected.items()):
            return False
        if "shopOpenClock" in row:
            # The shop was still affordable immediately after opening.
            original = dict(row, command=command, timeLeftSec=before, decisionSource=None)
            return valid_window(original, limit) and left <= row["shopOpenClock"]["afterSec"]
        return True
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return False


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


def _empty_board(live):
    counts = [live.track.deployed_chess_count(),
              *((v.get("self") or {}).get("deployCount") for v in (live.observed,live.model_state))]
    return all(type(v) is int and v == 0 for v in counts)


@dataclass(frozen=True)
class BuyWindow:
    """Carry the dispatch decision through selection, OCR and the confirmation press."""
    row: dict
    clock: object
    turn: tuple
    command: dict
    reserve: float
    deadline: float
    empty: bool

    @staticmethod
    def identity(live):
        s = live.state
        return (s.game, s.mode_id, s.round, s.stage_id, live.row.get("commandId"))

    def valid(self, live, until, counter):
        try:
            live.guard.check()
            current = live.prep_deadline()
            return (live.row is self.row and live.clock is self.clock
                    and live._desktop_buy_budget is self and self.turn == self.identity(live)
                    and self.turn[-1] in live._desktop_shop_submitted
                    and _number(self.row.get("reserveSec")) and self.row["reserveSec"] == self.reserve
                    and self.row.get("command") == live.command == self.command
                    and "result" not in self.row and not live.state.reconnecting
                    and all(_number(v) for v in (until,current,self.deadline,self.reserve))
                    and current <= self.deadline and _empty_board(live) == self.empty
                    and min(current,until) - counter() > (5 if self.empty else max(5,self.reserve)))
        except (AttributeError, KeyError, TypeError, ValueError, RuntimeError):
            return False


def dispatch(live, operation):
    """Last check before the native branch writes its pending device action.

    At this boundary changing Buy/Refresh into Ready would continue through
    the wrong native graph. Fail closed without recording a shop receipt.
    """
    from desktop_shop_debit import require_clear
    from desktop_sale_receipt import require_clear as require_sale_clear
    require_clear(live)
    require_sale_clear(live)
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
    empty = _empty_board(live)
    if not 5 < left <= min(key[0][3], budget + .006):
        raise RuntimeError("商店分派时整备余量不足或计时失效，未执行交易，请手动接管")
    if left <= reserve and not empty:
        if operation == cmd == "equip" and _late_equip(live, key, deadline, left):
            return True
        raise RuntimeError("商店分派时整备余量不足或计时失效，未执行交易，请手动接管")
    if operation == "buy":
        live._desktop_buy_budget = BuyWindow(row, live.clock, BuyWindow.identity(live),
                                            deepcopy(live.command), reserve, deadline, empty)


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
