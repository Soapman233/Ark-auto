"""Recover a failed prep step by observing again, never by replaying input.

Install after shop calibration, before Live.run imports live_bridge.dispatch.
The device_action context has already persisted the interrupted action's dirty
areas when execution reaches the outer Live.Step boundary.
"""

from functools import wraps
from time import perf_counter


_PICKER_MISSING = "The direction picker did not open after releasing the drag"
_SHOP_PREFLIGHT = (("Shop.Buy", "DoNothing"), ("Scene.ShopChoice", "DoNothing"),
                   ("Observe.UnexpectedScreen", "StopTask"))


class _NoPurchaseInput(RuntimeError):
    """The entire Maa task consisted of two routing nodes and StopTask."""


class _OperatorFull(_NoPurchaseInput):
    """A paid operator selection was vetoed on its pre-click frame."""


class _BuyWindowClosed(_NoPurchaseInput):
    """A paid order lost its dispatch budget before the first press."""


class _OperatorNameUnverified(_NoPurchaseInput):
    """The current card name did not corroborate the paid operator."""


def _capacity_stop(job, order):
    return _passive_stop(job, order, "_operator_full", "Desktop.OperatorFull")


def _passive_stop(job, order, flag, last):
    if (getattr(order, flag, None) is not True or order.reward_kind is not None
            or getattr(order, "_shop_blocked", None) is not True or getattr(order, "_joint_selection", None)
            or job.succeeded is not True or len(job.nodes) != 3):
        return False
    expected = (*_SHOP_PREFLIGHT[:2], (last, "StopTask"))
    return all(node.name == name and node.completed is True and node.recognition is not None
               and getattr(node.action, "success", None) is True
               and getattr(getattr(node.action, "action", None), "value", None) == action
               for node, (name, action) in zip(job.nodes, expected))


class _SelectedOnly(RuntimeError):
    """A unique, successful card tap; no purchase confirmation was sent."""

    def __init__(self, purchase, reward, *, blocked=False):
        super().__init__(f"Purchase confirmation did not open for engine slot {purchase['slot']}; "
                         "no confirmation sent")
        self.purchase, self.reward = purchase, reward
        self.blocked = blocked


def _selected(job, order, completed_data, *, pc=False):
    if job.succeeded is not True or len(job.nodes) not in (4, 5):
        return None
    nodes = list(job.nodes)
    blocked = nodes[-1].name == "Desktop.ShopBlocked"
    if blocked and (len(nodes) != 4 or getattr(order, "_shop_blocked", None) is not True):
        return None
    if len(nodes) == 5:
        empty = nodes.pop(3)
        if empty.name or empty.completed or empty.action is not None or empty.recognition is not None:
            return None
    expected = (*_SHOP_PREFLIGHT[:2], ("Shop.BuySlot", "LongPress" if pc else "Click"),
                ("Desktop.ShopBlocked" if blocked else "Shop.ConfirmationUnavailable", "StopTask"))
    for node, (name, action) in zip(nodes, expected):
        if (node.name != name or node.completed is not True or node.recognition is None
                or getattr(node.action, "success", None) is not True
                or getattr(getattr(node.action, "action", None), "value", None) != action):
            return None
    data = completed_data(job.nodes, "Shop.BuySlot") or {}
    purchase, pos = data.get("purchase") or {}, data.get("position") or {}
    if (not order.expected_id or purchase.get("pendingConfirmation")
            or purchase.get("id") != order.expected_id or pos.get("engineIndex") != order.slot
            or purchase.get("slot") != order.slot or purchase.get("price") != order.expected_price
            or type(pos.get("engineIndex")) is not int or pos.get("screenIndex") != purchase.get("screenSlot")
            or purchase.get("round") != order.expected_round
            or any(type(purchase.get(k)) is not int for k in ("shopLevel", "round", "slot", "price", "fundsBefore"))
            or not 0 <= purchase["price"] <= purchase["fundsBefore"]
            or order.reward_kind is not None and (order.reward_kind != "chess" or purchase["price"] != 0)):
        return None
    return purchase


def _recover_selected(live, error, guard):
    from desktop_shop_recovery import recover_selected
    return recover_selected(live, error, guard)


def _unsent(job):
    # StopTask can be reported as a successful task despite a failed offer.
    if len(job.nodes) not in (3, 4):
        return False
    trace = []
    for i, node in enumerate(job.nodes):
        # MaaFW may include an empty timed-out recognition before StopTask.
        if (i == 2 and not node.name and node.action is None
                and node.recognition is None and not node.completed):
            continue
        action = getattr(node.action, "action", None)
        trace.append((node.name, getattr(action, "value", None)))
    return tuple(trace) == _SHOP_PREFLIGHT


def _reason(live, error):
    command = getattr(live, "command", None) or {}
    name = command.get("name")
    if name != live.facts.get("command"):
        return None
    if (name in ("move", "g.move") and type(error) is RuntimeError
            and str(error) == _PICKER_MISSING
            and {"board", "hand"}.issubset(live.state.dirty_areas)):
        return "picker_missing"
    if name in ("buy", "g.buy") and isinstance(error, _NoPurchaseInput):
        return "shop_preflight"
    return None


def _recover(live, error, guard):
    if isinstance(error, _SelectedOnly):
        return _recover_selected(live, error, guard)
    reason = _reason(live, error)
    if reason is None:
        return False
    state, facts = live.state, live.facts
    rnd = state.round
    if (facts.get("screen") != "preparation" or not rnd or state.prep_round != rnd
            or state.pending_action or state.end_round == rnd
            or state.layout_step or state.layout_before or state.reconnecting
            or facts.get("rewardVisible") or facts.get("rewardPending")
            or state.pending_equipment_reward
            or (live.observed or {}).get("match", {}).get("round") != rnd):
        return False
    def recovery_budget():
        if getattr(live, "clock", None) is None:
            return True
        limit = live.prep_deadline()
        reserve = 29 if rnd in (live.gd.boss_round, live.gd.hidden_round) else 15
        return limit is not None and limit - perf_counter() > reserve
    # At most one fresh decision per failure category per round. Keep the
    # existing deadline, action count and cycle guard across re-observation.
    key = (state.game, rnd, reason)
    attempts = getattr(live, "_recovery_attempts", set())
    if key in attempts or (live.stop_event is not None and live.stop_event.is_set()) or not recovery_budget():
        return False
    if guard is not None:
        guard()
    state.check_prep_time("recovery")
    # Passive observer rejects late direction pickers, phase changes and
    # unrecognised frames. Never click to dismiss an ambiguous overlay.
    if (live.observe() != "preparation" or live._observation.get("round") != rnd
            or live._observation.get("canReady") is not True
            or (live.stop_event is not None and live.stop_event.is_set()) or not recovery_budget()):
        return False
    state.check_prep_time("recovery")
    live._recovery_attempts = attempts | {key}
    live._refresh_base = None
    live._inventory_verified = None
    live._collapsed = None
    live._shop_open = False
    result = {"reason": reason, "command": live.command, "inputReplayed": False,
              "dirtyAreas": list(state.dirty_areas)}
    if isinstance(error, _OperatorFull):
        result["operatorFull"] = True
    if isinstance(error, _BuyWindowClosed):
        result["buyWindowClosed"] = True
    if isinstance(error, _OperatorNameUnverified):
        result["operatorNameUnverified"] = True
    live.log({"decision": "prep recovery", "round": rnd, "screen": "preparation", "result": result})
    return True


def _install(bridge, shop, guard, *, pc=False):
    dispatch, task = bridge.dispatch, shop.run_task
    if getattr(dispatch, "_ladder_recovery", False) is True:
        return

    @wraps(task)
    def checked_task(tasker, name, *args, **kwargs):
        order = None
        if name == "Shop.Buy" and tasker is not None:
            from desktop_shop import joint_order
            order = joint_order(tasker)
            if order is not None:
                if len(args) != 1 or not isinstance(args[0], dict) or kwargs:
                    raise RuntimeError("Unexpected joint shop task signature")
                # Never re-open a late popup or confirm a card from an earlier
                # task. The first selection can only reach its own BuyPopup.
                args = ({**args[0], "Scene.ReopenPurchase": {"enabled": False},
                         "Scene.ConfirmPurchase": {"enabled": False}},)
        job = task(tasker, name, *args, **kwargs)
        if order is not None:
            if _passive_stop(job, order, "_name_blocked", "Desktop.OperatorNameUnverified"):
                raise _OperatorNameUnverified("干员姓名未核实，未点击购买")
            if _passive_stop(job, order, "_buy_window_closed", "Desktop.BuyWindowClosed"):
                raise _BuyWindowClosed("选卡前的时限或订单已变化，未点击购买")
            if _capacity_stop(job, order):
                raise _OperatorFull("干员已满，已在点击前取消本次购买")
            purchase = _selected(job, order, shop.completed_data, pc=pc)
            if purchase:
                raise _SelectedOnly(purchase, order.reward_kind is not None,
                                    blocked=job.nodes[-1].name == "Desktop.ShopBlocked")
        # A text-only "purchase did not complete" can also follow a confirmed
        # click. Only this exact, input-free trace permits a fresh shop query.
        if name == "Shop.Buy" and _unsent(job):
            raise _NoPurchaseInput("Shop.Buy preflight rejected the offer before any click")
        return job

    @wraps(dispatch)
    def checked_step(live, entry, facts):
        if entry != "Live.Step":
            return dispatch(live, entry, facts)
        try:
            return dispatch(live, entry, facts)
        except RuntimeError as error:
            if not _recover(live, error, guard):
                raise
            # Same return as Prep.Exit: Live.Snapshot -> Prep.Entry -> Prep.Read
            # -> Prep.Dirty -> Prep.Decide. No fake receipt or stale BoardNext.
            return "Live.Yield"

    checked_step._ladder_recovery = True
    bridge.dispatch = checked_step
    shop.run_task = checked_task


def install(guard=None, *, pc=False):
    from harness.screen import live_bridge, shop
    _install(live_bridge, shop, guard, pc=pc)
