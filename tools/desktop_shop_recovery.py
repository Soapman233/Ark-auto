"""Reconcile one selected shop card after a missing confirmation in joint mode.

Only the original one-tap native trace may enter here. A vanished panel is
neither a purchase receipt nor evidence that an operator joined the roster.
"""
from copy import copy
from math import isfinite
from time import perf_counter

from desktop_rescan_budget import full_window
import desktop_shop_debit as debit
import desktop_shop_level as upgrade
import desktop_sale_receipt as sale
import desktop_shop_field
import desktop_shop_orders as orders
import desktop_shop_window

_AREAS = {"board", "hand", "temp"}


def _mapping(live, purchase, reward):
    command, facts = live.command, live.facts
    own = live.observed["self"]
    shop = own["shop"]
    policy, slot, screen = command.get("slot"), purchase.get("slot"), purchase.get("screenSlot")
    cards = shop.get("slots")
    if (not all(type(n) is int and n >= 0 for n in (policy, slot, screen))
            or not isinstance(cards, list) or slot >= len(cards) or not cards[slot]
            or shop.get("level") != purchase["shopLevel"]
            or type(own.get("funds")) is not int or own["funds"] != purchase["fundsBefore"]
            or cards[slot].get("sold") is not False
            or any(cards[slot].get(k) != purchase[k] for k in ("id", "kind", "price"))):
        return None
    if reward:
        # Reward.Pending -> Reward.Enter may populate observed AFTER io_read
        # set rewardVisible. Require the actual new slots in either route.
        if (command.get("name") != "reward" or not (facts.get("rewardVisible") or facts.get("rewardPending"))
                or facts.get("rewardKind") not in (None, "chess") or shop.get("rewardPhase") is not True
                or purchase["kind"] != "chess" or purchase["price"] != 0 or policy != slot or slot >= 6
                or getattr(live, "reward_slot", None) != slot or not getattr(live, "offer", None)):
            return None
        from harness.screen.read import shop_reward_choices
        choices = shop_reward_choices(cards, min_cards=1, kind="chess", reward_phase=True)
        # AlphaArk uses a six-slot sparse view. The ordinal in the visible
        # three-card reward list is not the policy action index.
        if (not any(index == slot for index, _ in choices)
                or any(live.offer.get(k) != purchase[k] for k in ("kind", "id", "price"))
                or live.offer.get("sold") is not False):
            return None
    elif (command.get("name") not in ("buy", "g.buy") or command["name"] != facts.get("command")
          or policy != slot or shop.get("rewardPhase") is not False or purchase["price"] <= 0):
        return None
    return dict(policy=policy, engine=slot, screen=screen)


def _context(live, reward):
    # Do not mutate the failed observation or clear a pending equipment intent.
    from desktop_recovery import _eligible
    checked = live
    if reward:
        checked = copy(live)
        checked.facts = dict(live.facts, rewardVisible=False, rewardPending=False)
    return _eligible(checked)


def _paid(view, level):
    shop = view["self"]["shop"]
    return (shop.get("rewardPhase") is False and not any(shop.get(k) for k in
            ("levelPreview", "rewardPending", "rewardOffer")) and shop.get("level") == level
            and isinstance(shop.get("slots"), list)
            and any(isinstance(card, dict) and card.get("id") and type(card.get("price")) is int
                    and card["price"] > 0 for card in shop["slots"]))


def _first_shop_frame(live, guard):
    """The first passive shop check never supplies the policy or the ledger."""
    from desktop_recovery import _frame
    reader, state = live.reader, live.state
    rnd = state.round
    mode = getattr(getattr(live, "gd", None), "mode", None)
    special = mode.get("spRounds") if isinstance(mode, dict) else None
    if (live.req.get("device") != "adb" or live.req.get("mode") != "joint" or live.guard.pc
            or state.mode_id != "mode_multi_funny" or state.stage_id != "act3autochess_m01"
            or live.facts.get("holdingsApplied") is False  # preserve desktop_hud.rank_frame
            or getattr(live, "_grid_ticket", None) is not None
            or getattr(live, "_supply_started", None) is not None
            or type(reader).__module__ != "harness.screen.read" or type(reader).__name__ != "Reader"
            or {"read", "read_bonds"}.intersection(vars(reader))
            or not isinstance(special, (list, tuple)) or rnd in special
            or rnd in (live.gd.boss_round, live.gd.hidden_round)
            or mode["rounds"].get(str(rnd), {}).get("isSpPrepare") is not False):
        return _frame(live, guard)

    # Keep Reader.read's native hint updates and diagnostics. Suppress only
    # the unused bond rows of the one unhinted preparation preview. A later
    # ready check or the mandatory rescan always runs with the original reader.
    native = reader.read_bonds
    used = False

    def preview(frame, scene, *, leader=False):
        nonlocal used
        if (not used and scene == "preparation" and leader is False and live.reader is reader
                and live.state is state and state.round == rnd and reader.mode_id_hint is None
                and reader.stage_hint is None):
            used = True
            return None
        return native(frame, scene, leader=leader)

    reader.read_bonds = preview
    try:
        return _frame(live, guard)
    finally:
        if vars(reader).get("read_bonds") is preview:
            del reader.read_bonds


def recover_selected(live, error, guard):
    from desktop_core_guard import _ready_proof
    from desktop_recovery import _frame, _remaining, ready_context
    from desktop_shop import clear_paid_shop

    state, purchase, reward = live.state, error.purchase, error.reward
    key = (state.game, state.round, "shop_confirmation")
    attempts = getattr(live, "_recovery_attempts", set())
    if (not guard or not live.facts.get("multi") or not getattr(live, "clock", None)
            or key in attempts or state.round != purchase["round"] or state.end_round == state.round
            or state.layout_step is not None or state.layout_before is not None
            or state.shop_level != purchase["shopLevel"] or getattr(live, "_shop_rescan", None)
            or not _context(live, reward)):
        return False
    mapping = _mapping(live, purchase, reward)
    if not mapping or _remaining(live, guard) <= 5:
        return False
    state.check_prep_time("shop recovery")
    # Successful io_reward_submit normally clears this hint. A rejected reward
    # transaction never reaches that line. Read the new shop without this bias.
    if reward:
        live.reader.reward_kind_hint = None
    first = _first_shop_frame(live, guard)
    if not first or not _paid(first, purchase["shopLevel"]) or not clear_paid_shop(live, purchase):
        return False
    verified = ready_context(live, first)
    if (verified["funds"] != purchase["fundsBefore"] or not 0 < verified["deployed"] <= verified["cap"] <= 12
            or (state.game, state.round) != key[:2] or not _context(live, reward)):
        return False

    live._recovery_attempts = attempts | {key}
    if not reward:
        live._unconfirmed_card = (state.game, state.round, purchase["shopLevel"], purchase["slot"],
                                  purchase["id"], purchase["price"])
        # Only a different offer already seen before the interrupted tap
        # can be an independent copy. Never learn exceptions from a rescan.
        live._shop_copies = _copies(live, live.observed, getattr(live, "model_state", None), first)
    live.clock.clear_pending()
    live._refresh_base = live._inventory_verified = live._collapsed = None
    live.reader.preparation_frame = (None, None)
    live._shop_open = False
    live.mark_holdings_dirty("board", "hand", "temp")
    live.save()
    window = full_window(live)
    result = dict(reason=key[-1], command=live.command, selected=purchase, slotMap=mapping,
                  inputReplayed=False, confirmationSent=False, verifiedBoard=verified, fullWindow=window)
    if getattr(error, "blocked", False) is True:
        result["shopBlocked"] = True
    if not reward and live._shop_copies:
        result["copyOffers"] = [_offers(v) for v in (live.observed, live.model_state, first)]
    left = _remaining(live, guard)
    if (state.game, state.round) != key[:2] or not _context(live, reward) or left <= 5:
        return False
    state.check_prep_time("shop recovery commit")
    if round(left, 3) > window["reserveSec"]:
        result["continuation"] = "rescan"
        live._shop_rescan = (key[:2], verified, purchase["shopLevel"])
    else:
        # Do not spend the Ready margin scanning an already full, stable field.
        # Never infer full deployment from the pre-merge ledger.
        if (verified["deployed"] != verified["cap"] or live.track.deployed_chess_count() != verified["cap"]
                or live.observed["self"].get("deployCount") != verified["cap"]):
            return False
        last = _frame(live, guard)
        if (not last or not _paid(last, purchase["shopLevel"]) or ready_context(live, last) != verified
                or not clear_paid_shop(live, purchase) or (state.game, state.round) != key[:2]
                or not _context(live, reward) or live.track.deployed_chess_count() != verified["cap"]):
            return False
        left = _remaining(live, guard)
        if round(left, 3) <= 5 or left > window["reserveSec"]:
            return False
        state.check_prep_time("shop recovery ready")
        result.update(confirmedBoard=ready_context(live, last), continuation="ready")
        receipt = live.ready_battle(last)
        if (not _ready_proof(receipt, dict(mode=verified["modeId"], round=key[1]))
                or (state.game, state.round) != key[:2]):
            raise RuntimeError("商店恢复后没有收到同回合就绪回执")
        result["ready"] = receipt
        live.facts["screen"] = "battle"
    live.log(dict(decision="prep recovery", round=key[1], screen="preparation",
                  timeLeftSec=round(left, 3), result=result))
    if result["continuation"] == "ready":
        guard()
        live.io_battle()
    return True


def _quote(view, index):
    slots = ((view or {}).get("self", {}).get("shop") or {}).get("slots") or []
    card = slots[index] if 0 <= index < len(slots) else None
    if (isinstance(card, dict) and card.get("sold") is False and card.get("kind") in ("chess", "item")
            and card.get("id") and type(card.get("price")) is int and card["price"] > 0):
        return card["kind"], card["id"], card["price"]


def _offers(view):
    shop = view["self"]["shop"]
    return [list(q) if (q := _quote(view, i)) else None for i in range(len(shop["slots"]))]


def _refresh_view(view):
    """Keep the shop fields needed to replay the check, without the player's roster."""
    own, match = view["self"], view["match"]
    shop = own["shop"]
    slots = [{k: card.get(k) for k in ("kind", "id", "price", "sold")} for card in shop["slots"]]
    return dict(config=dict(modeId=view["config"]["modeId"]),
                match=dict(round=match["round"], stageId=match["stageId"]),
                self=dict(funds=own["funds"], bandId=own.get("bandId"),
                          shop=dict(level=shop["level"], refreshPrice=shop.get("refreshPrice"),
                                    rewardPhase=shop["rewardPhase"], slots=slots)))


def _copies(live, original, model, first):
    _, _, level, slot, cid, price = live._unconfirmed_card
    shop = original["self"]["shop"]
    selected = _quote(original, slot)
    if (not model or model["self"]["shop"].get("level") != level
            or not selected or selected[1:] != (cid, price)
            or not _quote(model, slot) == selected == _quote(first, slot)):
        return {}
    return {i: quote for i in range(len(shop["slots"])) if i != slot
            and (quote := _quote(original, i)) and quote[1] == cid
            and _quote(model, i) == quote == _quote(first, i)}


def _original_present(prior, view):
    quote = _quote(view, prior[3])
    return quote and quote[1:] == prior[4:] and view["self"]["shop"].get("level") == prior[2]


def repeats_paid(live, view, index):
    prior = getattr(live, "_unconfirmed_card", None)
    if not prior or prior[:2] != (live.state.game, live.state.round) or type(index) is not int:
        return False
    shop = view["self"]["shop"]
    cards = shop.get("slots") or []
    card = (cards[index] if 0 <= index < len(cards) else None) or {}
    if card.get("id") != prior[4]:
        return False
    copy_quote = getattr(live, "_shop_copies", {}).get(index)
    return not (index != prior[3] and copy_quote and _original_present(prior, view)
                and _original_present(prior, live.observed)
                and _quote(view, index) == copy_quote == _quote(live.observed, index))


def _rack(view):
    return tuple((p.get("kind"), p.get("id"), p.get("sold")) if p else None
                 for p in view["self"]["shop"]["slots"])


def _shop_turn(state):
    return state.game, state.round, state.mode_id, state.stage_id, state.band_id


def _same_shop(state, view, level):
    return (view["config"].get("modeId") == state.mode_id and view["match"].get("stageId") == state.stage_id
            and view["match"].get("round") == state.round and view["self"].get("bandId") in (None, state.band_id)
            and level == state.shop_level and _paid(view, level))


class _CopyPurchase:
    """One exception to the unresolved-card block, scoped to a single native order."""

    def __init__(self, live, view, prior, copies, index, quote):
        self.owner, self.turn, self.actions = live, _shop_turn(live.state), live.state.actions
        self.prior, self.original = prior, _quote(view, prior[3])
        self.copies, self.slot, self.quote = copies, index, quote
        # The new decision may follow a legitimate balance change or refund.
        self.funds = view["self"].get("funds")
        self.order = None
        self.revoked = False

    def matches(self, order, level, funds):
        live = self.owner
        if (self.revoked or self.order is not order or order._shop_owner is not live
                or live.tasker.screen_recognizers.desktop_wait_owner is not live
                or order.reader is not live.reader or live.reader._shop_copy is not self
                or _shop_turn(live.state) != self.turn or live.state.actions != self.actions
                or live._unconfirmed_card != self.prior or live._shop_rescan is not None
                or live._shop_copies is not self.copies or self.slot in self.copies
                or order.reward_kind is not None or order.slot != self.slot
                or order.expected_id != self.prior[4] or order.expected_price != self.quote[2]
                or order.expected_round != self.prior[1] or type(level) is not int or level != self.prior[2]
                or type(self.funds) is not int or funds != self.funds):
            return False
        for view in (live.observed, live.model_state):
            cash = view["self"].get("funds")
            if (type(cash) is not int or cash != self.funds or not _same_shop(live.state, view, level)
                    or _quote(view, self.prior[3]) != self.original or _quote(view, self.slot) != self.quote):
                return False
        return True


def _refresh_proof(live, receipt):
    if live._unconfirmed_card[:2] != (live.state.game, live.state.round):
        return None
    return _submitted_refresh(live, receipt)


def _submitted_refresh(live, receipt):
    """The native after.funds is an estimate. Bind it to the next full shop read."""
    state, row, view = live.state, live.row, live.observed
    own = view["self"]
    level, price = own["shop"].get("level"), own["shop"].get("refreshPrice")
    if (not isinstance(receipt, dict) or receipt.get("action") != "refresh"
            or receipt.get("clicked") is not True or row.get("decision") != "prep"
            or not row.get("commandId") or row.get("round") != state.round
            or row.get("command") != live.command or live.command.get("name") not in ("refresh", "g.refresh")
            or type(price) is not int or price not in (0, 1) or type(level) is not int
            or type(own.get("funds")) is not int or own["funds"] < price
            or not _same_shop(state, view, level) or not _same_shop(state, live.model_state, level)):
        return
    model = live.model_state["self"]
    before = dict(round=state.round, level=level, funds=own["funds"])
    funds = own["funds"] - price
    if (receipt.get("before") != before or receipt.get("after") != dict(before, funds=funds)
            or model.get("funds") != own["funds"] or model["shop"].get("level") != level
            or model["shop"].get("refreshPrice") != price or _rack(live.model_state) != _rack(view)
            or any(not card or (card.get("sold") is not True and not _quote(view, i))
                   for i, card in enumerate(own["shop"]["slots"]))):
        return
    return (_shop_turn(state), state.actions + 1, row["commandId"], view, level, funds, _rack(view))


def _refresh_read(state, view, level):
    """Unknown slots cannot prove a changed shop. Sold slots are explicit observations."""
    view = view or {}
    own, match = view.get("self") or {}, view.get("match") or {}
    shop = own.get("shop") or {}
    if ((view.get("config") or {}).get("modeId") != state.mode_id or match.get("stageId") != state.stage_id
            or match.get("round") != state.round or own.get("bandId") not in (None, state.band_id)
            or type(level) is not int or level != state.shop_level or shop.get("level") != level
            or shop.get("rewardPhase") is not False or any(shop.get(k) for k in
                                                          ("levelPreview", "rewardPending", "rewardOffer"))):
        return None
    slots = shop.get("slots")
    quotes = []
    for i, card in enumerate(slots if isinstance(slots, list) else ()):
        if isinstance(card, dict) and card.get("sold") is True:
            quotes.append(("sold",))
        elif (quote := _quote(view, i)) and isinstance(quote[1], str):
            quotes.append(quote)
        else:
            quotes = []
            break
    cash, price = own.get("funds"), shop.get("refreshPrice")
    unread = view.get("unread") or ()
    if "self.funds" in unread:
        cash = None
    if "self.shop.refreshPrice" in unread:
        price = None
    if "self.shop.slots" in unread:
        quotes = []
    return (cash if type(cash) is int and cash >= 0 else None,
            price if type(price) is int and price in (0, 1) else None,
            tuple(quotes) if quotes else None)


def _check_refresh_quote(live):
    """Compare the available decision inputs before dispatch, without another capture."""
    if getattr(live, "clock", None) is None or not (live.state.mode_id or "").startswith("mode_multi_"):
        return
    model = live.model_state["self"]
    shop = model.get("shop") or {}
    funds, price = model.get("funds"), shop.get("refreshPrice")
    level = getattr(live.state, "shop_level", None)
    if level is None:
        level = shop.get("level")
    # A routing-only view has no quote. An actual model shop must have a
    # usable price and balance, even if its rack has some unknown slots.
    free = getattr(live.state, "tactic_free_refreshes", None)
    if (("shop" in model or level is not None or funds is not None)
            and (type(funds) is not int or type(price) is not int or price not in (0, 1) or funds < price
                 or (type(free) is int and free > 0 and price != 0))):
        raise RuntimeError("刷新报价或余额未核实，未执行交易")
    for view in (live.observed, live.model_state, live.row.get("state") or {}):
        own = view.get("self") or {}
        seen = own.get("shop") or {}
        unread = view.get("unread") or ()
        free = seen.get("freeRefreshes")
        if ("self.funds" in unread or "self.shop.refreshPrice" in unread
                or any(value is not None and (type(value) is not int or value != expected)
                       for value, expected in ((own.get("funds"), funds), (seen.get("level"), level),
                                               (seen.get("refreshPrice"), price)))
                or (type(free) is int and free > 0 and price != 0)):
            raise RuntimeError("刷新报价、店级或余额与本轮决策不符，未执行交易")


_QUOTE = "Desktop.RefreshQuote"
_REJECTED = "Desktop.RefreshRejected"


def _visible_refresh(frame, expected):
    """Read the button independently of Reader.control_price's tactic cache."""
    from harness.screen.read import expanded_shop_level, screen_integer
    rnd, level, funds, price = expected
    if (screen_integer(frame, "Round.Number", r"回合([0-9]+)") != rnd
            or screen_integer(frame, "Screen.Funds") != funds):
        return False
    seen_level = expanded_shop_level(frame)
    if seen_level is not None and seen_level != level:
        return False
    digit = screen_integer(frame, "Screen.RefreshPrice")
    free = frame.hit("Shop.FreeRefresh")
    return (price == 0 and free and digit in (None, 0)) or (price == digit == 1 and not free)


def _standard_refresh(live):
    """Native RequestRefresh, distinct from the reverse-economy change_shop path."""
    if live.clock is None or live.req.get("mode") != "joint":
        return False
    mode, device = live.state.mode_id, live.req.get("device")
    return device in ("adb", "pc") and mode in ("mode_multi_funny", "mode_multi_abyss")


def _pending_key(live):
    """An approved tap or D key may have fired even if Maa never returned Submitted."""
    key = getattr(live, "_refresh_key", None)
    if key and key[0][:2] == (live.state.game, live.state.round):
        return key
    return None


def _key_receipt(live, result):
    key = _pending_key(live)
    if not key:
        return None
    turn, actions, command, quote = key
    rnd, level, funds, price = quote
    before = dict(round=rnd, level=level, funds=funds)
    if (turn != _shop_turn(live.state) or actions != live.state.actions
            or command != live.row.get("commandId") or live.row.get("command") != live.command
            or live.command.get("name") not in ("refresh", "g.refresh")
            or not isinstance(result, dict) or result.get("action") != "refresh"
            or result.get("clicked") is not True or result.get("before") != before
            or result.get("after") != dict(before, funds=funds - price)
            or any(type(n) is not int for side in ("before", "after") for n in result[side].values())):
        raise RuntimeError("刷新按键回执与当前指令不符，未确认扣费，请核对商店")
    return key


class _RefreshQuote:
    """One refresh. The callback shares the native input frame."""
    def __init__(self, live, tasker):
        self._shop_owner, self.reader, self.tasker = live, live.reader, tasker
        self.turn, self.expected_round = _shop_turn(live.state), live.state.round
        self.row, self.command = live.row, live.row["commandId"]
        self.reserve = live.row["reserveSec"]
        self.empty = (live.track.deployed_chess_count() == 0 and
                      all(v["self"].get("deployCount") == 0 for v in (live.observed, live.model_state)))
        self.deadline = live.prep_deadline()
        self.quote = self._quote()
        self.attempted = self.approved = False

    def _quote(self):
        live = self._shop_owner
        own = live.model_state["self"]
        return live.state.round, own["shop"]["level"], own["funds"], own["shop"]["refreshPrice"]

    def _current(self):
        live = self._shop_owner
        live.guard.check()
        deadline = live.prep_deadline()
        return (_standard_refresh(live) and live.tasker is self.tasker
                and self.tasker.screen_recognizers.desktop_wait_owner is live
                and live.reader is self.reader and self.reader.mode_id_hint == self.turn[2]
                and self.turn == _shop_turn(live.state) and live.row is self.row
                and live.row.get("commandId") == self.command and live.row.get("reserveSec") == self.reserve
                and self.command in live._desktop_shop_submitted and live.row.get("command") == live.command
                and live.command.get("name") in ("refresh", "g.refresh") and self._quote() == self.quote
                and type(deadline) in (int, float) and isfinite(deadline) and deadline <= self.deadline)

    def analyze(self, context, argv):
        import json
        from desktop_shop import _shop_window
        from harness.screen.native import Frame
        kind = json.loads(argv.custom_recognition_param)
        if kind == _REJECTED:
            return (0, 0, 1, 1) if self.attempted and not self.approved else None
        if kind != _QUOTE or self.attempted:
            return None
        self.attempted = True
        self._shop_started = perf_counter()
        if argv.image.shape != (720, 1280, 3) or not self._current() or _pending_key(self._shop_owner):
            return None
        frame = Frame(context, argv.image)
        if not _shop_window(self, frame, False) or not _visible_refresh(frame, self.quote):
            return None
        live = self._shop_owner
        _check_refresh_quote(live)
        if not self._current():
            return None
        left = min(self._shop_clock[2], live.prep_deadline()) - perf_counter()
        if left <= 5 or (left <= self.reserve and not self.empty):
            return None
        # Keep this barrier across exceptions and even a new command ID.
        # Only a matching native receipt can replace it with a shop check.
        live._refresh_key = self.turn, live.state.actions, self.command, self.quote
        self.approved = True
        return (0, 0, 1, 1)


def refresh_task(live, task, tasker, entry, override):
    """Keep the original action, target and navigation. Reject stale HUDs before input."""
    if not _standard_refresh(live):
        return task(tasker, entry, override)
    from harness.screen.session import task_recognition
    links = tasker.screen_recognizers.resource.get_node_data("Scene.RackAccess")["next"]
    if override or not links or links[0].get("name") != "Scene.Command" or not links[0].get("anchor"):
        raise RuntimeError("刷新入口已变化，未提交交易")
    gate = _RefreshQuote(live, tasker)
    options = {
        "Shop.RefreshKnown": dict(recognition="And",
                                  all_of=["Shop.FreezeEnabledColor", "Scene.RackVisible", _QUOTE]),
        "Scene.RackAccess": dict(next=[links[0], _REJECTED, *links[1:]]),
        _QUOTE: dict(recognition="Custom", custom_recognition="ArkShopControl",
                     custom_recognition_param=_QUOTE),
        _REJECTED: dict(recognition="Custom", custom_recognition="ArkShopControl",
                        custom_recognition_param=_REJECTED, action="StopTask",
                        pre_delay=0, post_delay=0, max_hit=1),
    }
    with task_recognition(tasker, "ArkShopControl", gate):
        result = task(tasker, entry, options)
    if not gate.approved:
        raise RuntimeError("未能核实当前刷新价格、余额或时限，已停止刷新，请核对商店")
    if not gate._current():
        raise RuntimeError("刷新回执与当前整备不符，请手动核对商店")
    now = perf_counter()
    live.start_prep_timer(gate.expected_round, now, max(0, gate._shop_clock[2] - now))
    return result


def _previous_refresh(live):
    return getattr(live, "_previous_paid", None) or getattr(live, "_previous_free", None)


def _carry_refresh(live, result):
    """Keep a pending refresh over receipts that cannot settle it or change the rack."""
    prior = _previous_refresh(live)
    if not prior or prior[0] != _shop_turn(live.state) or prior[1] != live.state.actions:
        return None
    command = live.command.get("name", "").removeprefix("g.")
    if command in ("move", "freeze", "equip", "destroy", "cancel") or (
            command == "buy" and isinstance(result, dict)
            and (result.get("submitted") is False or result.get("alreadyTracked") is True)):
        return (prior[0], prior[1] + 1, *prior[2:])
    return None


def _refresh_ready_window(live):
    """Let the outer joint clock veto a late proposal. Dispatch always rechecks."""
    if not _previous_refresh(live) or live.clock is None:
        return False
    from desktop_clock import remaining_seconds
    left = remaining_seconds(live.prep_deadline())
    boss = live.state.round in (live.gd.boss_round, live.gd.hidden_round)
    return (live.model_state["self"].get("canReady") is True and live.track.deployed_chess_count() > 0
            and (left is None or left <= live.clock._reserve_for(live.command["name"], boss)))


def _paid_snapshot(live, receipt):
    """A click creates a pending cost even if the original rack was incomplete.

    Never use this weaker record to release a disputed purchase.
    """
    if (getattr(live, "clock", None) is None
            or (live.state.mode_id != "mode_multi_funny" and not _standard_refresh(live))
            or receipt.get("action") != "refresh" or receipt.get("clicked") is not True):
        return None
    state, row = live.state, live.row
    level = state.shop_level
    first = _refresh_read(state, live.observed, level)
    model = _refresh_read(state, live.model_state, level)
    if first and model and first[1] == model[1] == 0:
        return None
    before, rack, offers = None, (), None
    if (first and first == model and first[1] == 1 and first[0] and first[2]
            and row.get("commandId") and row.get("decision") == "prep" and row.get("round") == state.round
            and row.get("command") == live.command and live.command.get("name") in ("refresh", "g.refresh")):
        prior = dict(round=state.round, level=level, funds=first[0])
        if receipt.get("before") == prior and receipt.get("after") == dict(prior, funds=first[0] - 1):
            before, rack, offers = first[0], _rack(live.observed), first[2]
    return _shop_turn(state), state.actions + 1, row.get("commandId"), level, before, rack, offers


def _free_snapshot(live, key):
    """The tactic counter is decremented locally, so it cannot prove a new rack."""
    turn, actions, command, (_, level, funds, _) = key
    first = _refresh_read(live.state, live.observed, level)
    model = _refresh_read(live.state, live.model_state, level)
    offers = None
    if (first and first == model and first[:2] == (funds, 0)
            and all(_complete_rack(live.state, v, level) for v in (live.observed, live.model_state))):
        offers = first[2]
    return turn, actions + 1, command, level, funds, (), offers


def _stale_refresh(live, view):
    proof = _previous_refresh(live)
    if not proof:
        return False
    turn, actions, _, level, before, _, offers = proof
    current = _shop_turn(live.state)
    if current[:2] != turn[:2] or live.state.actions != actions:
        return False
    read = _refresh_read(live.state, view, level)
    if current != turn or not read:
        return True
    funds, price, slots = read
    if proof is live._previous_free:
        # Neither a changed price nor the disappearance of FREE proves delivery.
        # Require a new, available identity and an unchanged balance.
        return (not _complete_rack(live.state, view, level) or funds != before or not offers or not slots
                or len(slots) != len(offers)
                or not any(new != ("sold",) and new[:2] != old[:2] for old, new in zip(offers, slots)))
    if price == 0:
        # A new FREE badge alone cannot settle the preceding paid input.
        # A paid-to-free switch needs the debit or an actual replacement,
        # not a repriced card, a sold badge or a local tactic counter.
        return (before is None or not slots or len(slots) != len(offers)
                or not _complete_rack(live.state, view, level)
                or not (funds == before - 1 or funds == before and any(
                    new != ("sold",) and new[:2] != old[:2] for old, new in zip(offers, slots))))
    # A sold badge can appear after a declined purchase. At unchanged
    # balance it does not establish that a new offer was drawn.
    return (price != 1 or before is None or not slots or len(slots) != len(offers)
            or not (funds == before - 1 or funds == before and any(
                new != old and new != ("sold",) for old, new in zip(offers, slots))))


def _verified_refresh(live, proof):
    turn, actions, command_id, previous, level, funds, rack = proof
    state, view = live.state, live.observed
    own = view["self"]
    if (_shop_turn(state) != turn or state.actions != actions or live.row.get("commandId") != command_id
            or view is previous or not _same_shop(state, view, level)
            or type(own.get("funds")) is not int or own["funds"] != funds):
        return False
    current = _rack(view)
    return (len(current) == len(rack) and current != rack
            and all(_quote(view, i) for i in range(len(current))))


def _complete_rack(state, view, level):
    read = _refresh_read(state,view,level)
    if read is None or None in read:
        return False
    # The HUD normally omits per-slot frozen flags and free-refresh counters.
    # Only fields needed for the verified transaction may veto this proof.
    for field in view.get("unread") or ():
        if (not isinstance(field,str) or field in ("self.shop","self.shop.level","self.shop.rewardPhase")
                or (field.startswith("self.shop.slots[") and not field.endswith("].frozen"))):
            return False
    return True


def _order_refresh(live, receipt):
    if not orders.active(live) or not isinstance(receipt,dict) or receipt.get("action")!="refresh":
        return None
    proof = _submitted_refresh(live,receipt)
    if proof and all(_complete_rack(live.state,view,proof[4]) for view in (live.observed,live.model_state)):
        return proof


def _rescan_conflicts(live, before, view, result):
    """Keep an existing disputed location across a second tracker assignment."""
    from desktop_recovery import _record_conflicts
    old = before["track"]
    prior = getattr(live, "core_conflicts", None) or {}
    _record_conflicts(live, before, view, result)
    if not prior:
        return
    now = live.track.to_screen(include_overflow=True)["self"]
    current = {f'{p["row"]},{p["col"]}': p for p in now["board"]}
    present = {p["uid"] for p in now["board"] + now["hand"] if p}
    previous = {p["uid"] for p in [*old["board"].values(), *old["hand"]] if p}
    origins = getattr(live, "_reserve_origins", {})
    state = live.state
    added = [(i, p) for i, p in enumerate(now["hand"]) if p and p["uid"] not in previous]
    lost = previous - present
    for area, slots in (("hand", enumerate(old["hand"])), ("board", old["board"].items())):
        for loc, piece in slots:
            if not piece or piece["uid"] in present:
                continue
            name = prior.get(piece["uid"])
            if name not in live.style["core"]:
                continue
            origin = (live.track, state.game, state.mode_id, state.band_id, name)
            if piece["uid"] in origins and origins[piece["uid"]] != origin:
                continue
            target = now["hand"][loc] if area == "hand" else current.get(loc)
            # The disputed hand card can also move to an empty slot and
            # receive a fresh UID. Only transfer a unique matching core.
            if target is None and area == "hand" and len(lost) == len(added) == 1:
                index, arrived = added[0]
                if (not old["hand"][index] and arrived["kind"] == "chess"
                        and (live.gd.chess(arrived["id"]) or {}).get("name") == name):
                    target = arrived
            if (not target or target["kind"] != "chess" or target["uid"] in previous
                    or target["uid"] in live.core_conflicts):
                continue
            uid = target["uid"]
            live.core_conflicts[uid] = name
            result.setdefault("coreConflicts", {})[uid] = name
            if area == "hand":
                origins[uid] = origin
                live._reserve_origins = origins


def _reserve_pair(live, view, read_plan=None):
    """Snapshot only an existing disputed normal pair, never a prior turn's plan."""
    origins=getattr(live,"_reserve_origins",None)
    conflicts=getattr(live,"core_conflicts",None)
    if not origins or not conflicts or len(conflicts)<2:
        return None
    state=live.state
    if (not live.a.multi or live.req.get("mode")!="joint" or live.style.get("status")!="rules"
            or state.holdings_round not in (state.round-1,state.round)
            or state.mode_id!=live.gd.mode_id or state.stage_id!=view["match"].get("stageId")
            or state.round!=view["match"].get("round") or type(state.actions) is not int
            or view.get("config",{}).get("modeId") not in (None,state.mode_id)
            or not state.band_id or view["self"].get("bandId") not in (None,state.band_id)):
        return None
    from desktop_core_guard import _name, _variant
    chess=live.gd.raw["chess"]
    before=live.track.to_screen(include_overflow=True)["self"]
    hand=before["hand"]
    pair=[p for p in hand if p and p["uid"] in conflicts]
    if (len(hand)!=10 or len(pair)!=2 or pair[0]["id"]!=pair[1]["id"]
            or any(p and p["uid"] in conflicts for p in before["board"]+before["temp"])):
        return None
    name=_name(chess,pair[0])
    variant=_variant(chess,pair[0])
    origin=(live.track,state.game,state.mode_id,state.band_id,name)
    if (not variant or variant[1] or name not in live.style["core"]
            or any(p.get("kind")!="chess" or p.get("items")!=[] or conflicts[p["uid"]]!=name
                   or origins.get(p["uid"])!=origin for p in pair)):
        return None
    grant=None
    if (state.mode_id=="mode_multi_funny" and state.band_id=="band_jesica"
            and state.holdings_round==state.round-1
            and (read_plan is None or read_plan[0]==state.holdings_round)):
        # The rightmost free slot must be determined before reconciliation.
        from harness.runtime.prep_holdings import scheduled_rack_slot
        grant=scheduled_rack_slot(live.track,state.band_id,state.round)
    return origin,state.round,state.stage_id,state.actions,live.style["id"],before,pair,grant


def _carry_pair(live,view,baseline,result):
    """Retain ambiguity across one atomic hand + field read, not a transaction."""
    origin,rnd,stage,actions,style,before,pair,grant=baseline
    tracker,game,mode,band,name=origin
    state=live.state
    if (tracker is not live.track or (game,mode,band,rnd,stage,actions,style)!=(
            state.game,state.mode_id,state.band_id,state.round,state.stage_id,state.actions,live.style["id"])
            or state.holdings_round!=rnd or state.dirty_areas or live.facts.get("holdingsApplied") is not True
            or result.get("applied") is False or result.get("boardSource")!="screen"
            or not {"hand","board"}.issubset(result.get("reads",{}))
            or view["match"].get("round")!=rnd or view["match"].get("stageId")!=stage):
        return
    after=tracker.to_screen(include_overflow=True)["self"]
    if (len(after["hand"])!=10 or before["board"]!=after["board"]
            or any(old and new and old!=new for old,new in zip(before["hand"],after["hand"]))):
        return
    def held(roster):
        return [p for k in ("board","hand","temp") for p in roster[k] if p]
    old,new=held(before),held(after)
    for roster in (old,new):
        ids=[p["uid"] for p in roster]
        if any(type(uid) is not int or uid<=0 for uid in ids) or len(set(ids))!=len(ids):
            return
    previous={p["uid"]:p for p in old}
    current={p["uid"]:p for p in new}
    lost=previous.keys()-current.keys()
    added=current.keys()-previous.keys()
    if before["temp"]!=after["temp"]:
        if (not grant or live.gd.mode_id!=mode or view["self"].get("bandId") not in (None,band)
                or view.get("config",{}).get("modeId") not in (None,mode)
                or result["reads"].get("temp")!="scheduled fixed equipment"
                or len(before["temp"])!=5 or len(after["temp"])!=5):
            return
        slot,item_id=grant
        reward=after["temp"][slot]
        if (result.get("rackSlots")!=[slot] or before["temp"][slot] is not None
                or not reward or reward.get("kind")!="item" or reward.get("id")!=item_id
                or reward.get("items")!=[] or reward.get("boughtRound")
                or reward["uid"]<=max(previous) or reward["uid"] in live.core_conflicts
                or any(a!=b for i,(a,b) in enumerate(zip(before["temp"],after["temp"])) if i!=slot)):
            return
        # Ignore only this verified addition. Keep the item in the actual ledger.
        added.remove(reward["uid"])
    if (lost!={p["uid"] for p in pair} or len(added)!=2 or min(added)<=max(previous)
            or any(previous[u]!=current[u] for u in previous.keys() & current.keys())
            or any(live.core_conflicts.get(u)!=name or live._reserve_origins.get(u)!=origin for u in lost)
            or any(u in live.core_conflicts or current[u].get("kind")!="chess" or current[u]["id"]!=pair[0]["id"]
                   or current[u].get("items")!=[] or current[u].get("boughtRound") for u in added)):
        return
    # Preserve the old UIDs for the existing checked-roster expiry path. Never
    # assert which card was the original elite, or generate a sale/ready input.
    for uid in sorted(added):
        live.core_conflicts[uid]=name
        live._reserve_origins[uid]=origin
    result["coreCarry"]=dict(removed=sorted(lost),protected=sorted(added))


class ShopRecovery:
    """Keep a stale roster out of the policy until the native ledger commits."""
    _shop_rescan = None
    _shop_refresh = None
    _previous_paid = None
    _previous_free = None

    def _receipt(self, result):
        key = _key_receipt(self, result)
        desktop_shop_field.invalidate(self)
        self._order_refresh = _order_refresh(self,result)
        carry = _carry_refresh(self, result)
        carry_free = carry and self._previous_free is not None
        self._shop_refresh = None
        self._previous_paid = self._previous_free = None
        self._refresh_seen = False
        free = _free_snapshot(self, key) if key and key[3][3] == 0 else None
        paid = (_paid_snapshot(self, result) if not free and isinstance(result, dict)
                and result.get("action") == "refresh" else None)
        proof = (_refresh_proof(self, result) if getattr(self, "_unconfirmed_card", None)
                 and isinstance(result, dict) and result.get("action") == "refresh" else None)
        if proof:
            result = dict(result, shopRefresh=dict(sourceCommandId=proof[2], actions=self.state.actions,
                                                  view=_refresh_view(self.observed)))
        value = super()._receipt(result)
        upgrade.submitted(self, result)
        debit.submitted(self, getattr(self, '_debit_order', None), result)
        sale.submitted(self, result)
        self._shop_withdraw = desktop_shop_field.withdrawn(self, result)
        if proof and self.state.actions == proof[1]:
            self._shop_refresh = proof
        if free and self.state.actions == free[1]:
            self._previous_free = free
        elif paid and self.state.actions == paid[1]:
            self._previous_paid = paid
        elif carry and self.state.actions == carry[1]:
            if carry_free:
                self._previous_free = carry
            else:
                self._previous_paid = carry
            self._refresh_seen = True
        if key:
            if self.state.actions != key[1] + 1 or _previous_refresh(self) is None:
                raise RuntimeError("刷新按键未能关联商店记录，请手动核对商店")
            self._refresh_key = None
        return value

    def _check_shop_rescan(self, view):
        if self._shop_rescan is None:
            return
        from desktop_recovery import ready_context
        key, verified, level = self._shop_rescan
        if (key != (self.state.game, self.state.round) or not _context(self, False)
                or self.state.shop_level != level or not _paid(view, level)
                or ready_context(self, view) != verified
                or view["self"].get("bandId") not in (None, self.state.band_id)
                or not _AREAS.issubset(self.state.dirty_areas)):
            raise RuntimeError("商店恢复期间场面变化，已停止使用旧阵容，请手动接管")

    def io_read(self, entry):
        desktop_shop_field.invalidate(self)
        fresh, self._order_refresh = getattr(self,"_order_refresh",None), None
        proof, self._shop_refresh = self._shop_refresh, None
        with sale.observe(self, entry):
            if getattr(self, "_level_ticket", None) is not None:
                result = upgrade.read(self, entry, super().io_read)
            else:
                native = super().io_read
                result = debit.read(self, entry, lambda key: upgrade.observe(self,key,native))
            self._check_shop_rescan(self.observed)
        previous_refresh = _previous_refresh(self)
        if (entry == "Screen.ReadPreparation" and previous_refresh
                and not self._refresh_seen and self._shop_rescan is None
                and self.row.get("commandId") == previous_refresh[2] and _stale_refresh(self, self.observed)):
            self._refresh_seen = True
            from desktop_recovery import _remaining
            # Only re-read the screen. The policy, tracker and input graph have
            # not run for this observation. Preserve the original round deadline.
            if _remaining(self, self.guard.check) > full_window(self)["reserveSec"]:
                deadline, clock = self.prep_deadline(), self.clock
                prior = self.observed
                result = super().io_read(entry)
                self.guard.check()
                turn, actions, cid, level = previous_refresh[:4]
                current = self.prep_deadline()
                if (_previous_refresh(self) is not previous_refresh or _shop_turn(self.state) != turn
                        or self.state.actions != actions or self.observed is prior
                        or self.row.get("commandId") != cid or _refresh_read(self.state, self.observed, level) is None
                        or clock is None or self.clock is not clock
                        or not all(type(t) in (int, float) and isfinite(t) for t in (deadline, current))
                        or current > deadline or _remaining(self, self.guard.check) <= 0):
                    raise RuntimeError("刷新重读期间商店或时限已变化，请手动核对")
        if (fresh and entry=="Screen.ReadPreparation" and _complete_rack(self.state,self.observed,fresh[4])
                and _verified_refresh(self,fresh)):
            self._spent_listings = None
        if proof and entry == "Screen.ReadPreparation" and _verified_refresh(self, proof):
            self.log(dict(screen="preparation", round=self.state.round, decision="shop refresh verified",
                          result=dict(sourceCommandId=proof[2], actions=self.state.actions,
                                      view=_refresh_view(self.observed))))
            self._unconfirmed_card = None
            self._shop_copies = {}
        elif getattr(self, "_shop_copies", None):
            self._shop_copies = {i: q for i, q in self._shop_copies.items()
                                 if _original_present(self._unconfirmed_card, self.observed)
                                 and _quote(self.observed, i) == q}
        return result

    def refresh_holdings(self, s, board, **kwargs):
        from desktop_sale_guard import before_roster, observe_roster
        previous = before_roster(self)
        result = self._refresh_shop_holdings(s, board, **kwargs)
        # Native success returns reads and boardSource without an applied
        # field. Only a rejected reconciliation explicitly sets it false.
        if result.get("applied") is not False:
            observe_roster(self,previous)
            sale.reconciled(self,s,result)
        return result

    def _refresh_shop_holdings(self, s, board, **kwargs):
        desktop_shop_field.invalidate(self)
        if self._shop_rescan is None:
            ticket = getattr(self,"_debit_scan",None)
            if ticket is not None:
                debit.before_scan(self,ticket,s)
            pair=_reserve_pair(self,s,kwargs.get("read_plan"))
            from desktop_shop_elite import monitor
            with monitor(self,ticket):
                result=super().refresh_holdings(s,board,**kwargs)
            if ticket is not None and result.get("applied") is not False:
                debit.after_scan(self,ticket,result)
            if pair:
                _carry_pair(self,s,pair,result)
            return result
        self.guard.check()
        self._check_shop_rescan(s)
        from desktop_recovery import _remaining
        if _remaining(self, self.guard.check) <= full_window(self)["reserveSec"]:
            raise RuntimeError("商店恢复时剩余时间不足以重读，请手动接管")
        # force clears the native same-round identity/review cache, including
        # the pre-merge pair of operators. A full roster is rebuilt atomically.
        kwargs["force"] = True
        kwargs.pop("read_plan", None)
        from desktop_recovery import _before_scan
        style = getattr(self, "style", None) or {}
        rules = style.get("status") == "rules" and style.get("core")
        before = _before_scan(self) if rules or getattr(self, "_shop_copies", None) else None
        result = super().refresh_holdings(s, board, **kwargs)
        self.guard.check()
        if result.get("applied") is False:
            return result  # Keep the engine's original unresolved-board handling.
        key, verified, _ = self._shop_rescan
        if (key != (self.state.game, self.state.round) or self.state.holdings_round != key[1]
                or self.facts.get("holdingsApplied") is not True or self.state.dirty_areas
                or result.get("boardSource") != "screen" or set(result.get("reads", ())) != _AREAS
                or self.track.deployed_chess_count() != verified["deployed"]):
            raise RuntimeError("商店恢复后未能核对全部持有物，请手动接管")
        if rules:
            _rescan_conflicts(self, before, s, result)
        if getattr(self, "_shop_copies", None):
            cid = self._unconfirmed_card[4]
            old = before["track"]
            new = self.track.to_screen(include_overflow=True)["self"]
            was = {p["uid"] for p in [*old["board"].values(), *old["hand"]] if p and p["id"] == cid}
            now = {p["uid"] for p in new["board"] + new["hand"] if p and p["id"] == cid}
            result["copyScan"] = dict(before=sorted(was), after=sorted(now), offers=_offers(s))
            if was != now:
                self._shop_copies = {}
        result["shopReconciled"] = True
        self._shop_rescan = None
        desktop_shop_field.arm(self, s)
        return result

    def io_decide(self):
        debit.require_clear(self)
        sale.require_clear(self)
        self._shop_field_move = None
        self._shop_field_end = None
        if self._shop_rescan is not None:
            raise RuntimeError("商店恢复尚未完成，已阻止使用旧阵容")
        if getattr(self, "_shop_field_scan", None) is not None:
            with desktop_shop_field.decision(self):
                result = super().io_decide()
        else:
            result = super().io_decide()
        if self.command.get("name") in ("refresh", "g.refresh") and not _refresh_ready_window(self):
            self._check_repeat_refresh()
        if (self.command.get("name") in ("buy", "g.buy")
                and repeats_paid(self, self.model_state, self.command.get("slot"))):
            own, hud, rnd = self.model_state["self"], self.observed["self"], self.state.round
            count = self.track.deployed_chess_count()
            cap = hud.get("deployCap")
            if (type(count) is not int or type(cap) is not int or not 0 < count <= cap <= 12
                    or type(own.get("deployCap")) is not int or own["deployCap"] != cap
                    or any(v.get("canReady") is not True or type(v.get("deployCount")) is not int
                           or v["deployCount"] != count for v in (own, hud))
                    or not _context(self, False) or self.state.dirty_areas
                    or self.model_state["match"]["round"] != rnd):
                raise RuntimeError("已阻止重复购卡，请手动检查部署")
            if count < cap:
                # A rejected purchase is not a deployment decision. Preserve
                # the clock's Ready window only while it is still actionable.
                from desktop_recovery import _MIN_READY, _ready_reserve, _remaining
                left = _remaining(self, self.guard.check)
                if not (_MIN_READY < left <= _ready_reserve(self)
                        or left > _ready_reserve(self) and desktop_shop_field.no_field_ready(self)):
                    raise RuntimeError("已阻止重复购卡，场上尚未满编，请手动检查部署")
            self.guard.check()
            self.state.check_prep_time("duplicate card")
            self.clock.clear_pending()
            self.replace_command("shop-guard", {"name":"ready"}, None, "ready")
        desktop_shop_field.bind_command(self)
        return result

    def begin_end(self, *args, **kwargs):
        debit.require_clear(self)
        sale.require_clear(self)
        return super().begin_end(*args, **kwargs)

    def io_sell(self):
        debit.require_clear(self)
        sale.require_clear(self)
        return super().io_sell()

    def remove_visible(self, op, uid, round_number, stage_id):
        if op == "sell" and self.req.get("mode") == "joint":
            sale.require_clear(self)
            # Also covers end-of-round room making, before device_action
            # writes pending state or any native detail panel can open.
            from desktop_sale_guard import check_sale
            check_sale(self, uid)
        return super().remove_visible(op, uid, round_number, stage_id)

    def io_move(self):
        debit.require_clear(self)
        sale.require_clear(self)
        row = getattr(self, "row", None) or {}
        if getattr(self, "_shop_field_move", None) is not None or (row.get("alphaArk") or {}).get("shopField"):
            desktop_shop_field.before_move(self)
        return super().io_move()

    def io_buy(self):
        desktop_shop_window.dispatch(self, "buy")
        orders.check(self)
        self._debit_order = debit.capture(self)
        try:
            return super().io_buy()
        finally:
            self._debit_order = None

    def _check_repeat_refresh(self):
        if _pending_key(self):
            raise RuntimeError("前一次刷新按键回执未核实，已阻止再次刷新，请核对商店")
        prior = _previous_refresh(self)
        if not prior or _shop_turn(self.state)[:2] != prior[0][:2] or self.state.actions != prior[1]:
            return
        if (_stale_refresh(self, self.observed) or _stale_refresh(self, self.model_state)
                or _refresh_read(self.state, self.observed, prior[3])
                   != _refresh_read(self.state, self.model_state, prior[3])):
            if prior is self._previous_free:
                raise RuntimeError("免费刷新后的新货格或余额未核实，已阻止再次刷新，请核对商店")
            raise RuntimeError("付费刷新后的余额或货格变化未核实，已阻止再次付费，请核对商店")

    def io_refresh(self):
        self._check_repeat_refresh()
        _check_refresh_quote(self)
        desktop_shop_window.dispatch(self, "refresh")
        session = getattr(getattr(self, "tasker", None), "screen_recognizers", None)
        if _standard_refresh(self) and getattr(session, "desktop_wait_owner", None) is not self:
            raise RuntimeError("未能绑定当前多人刷新任务，未提交交易")
        return super().io_refresh()

    def io_level(self):
        desktop_shop_window.dispatch(self, "level")
        return upgrade.dispatch(self, super().io_level)

    def io_upgrade(self):
        if _standard_refresh(self) or getattr(self, "_level_ticket", None) is not None:
            raise RuntimeError(upgrade.ERROR)
        return super().io_upgrade()

    def io_freeze(self):
        desktop_shop_window.dispatch(self, "freeze")
        return super().io_freeze()

    def io_equip(self):
        if desktop_shop_window.dispatch(self, "equip"):
            return  # Native Prep.Ready now owns the action and its receipt.
        return super().io_equip()

    def io_equip_board(self):
        from desktop_rack_receipt import finish
        super().io_equip_board()
        finish(self)

    def io_equip_hand(self):
        from desktop_rack_receipt import finish
        super().io_equip_hand()
        finish(self)

    def io_destroy(self):
        desktop_shop_window.dispatch(self, "destroy")
        return super().io_destroy()

    def io_ready(self):
        debit.require_clear(self)
        if (getattr(getattr(self, "_shop_field_end", None), "row", None) is not None
                or "shopNoField" in (getattr(self, "row", None) or {})):
            desktop_shop_field.before_ready(self)
        return super().io_ready()

    def _buy(self, a, st, *, slot=None):
        ticket = orders.order(self,st,slot)
        result = self._send_purchase(a,st,slot=slot)
        orders.record(self,ticket,result)
        return result

    def _send_purchase(self, a, st, *, slot=None):
        if self._shop_rescan is not None:
            raise RuntimeError("已阻止重复点选未确认的商店卡牌")
        prior = getattr(self, "_unconfirmed_card", None)
        if not prior or prior[:2] != (self.state.game, self.state.round):
            return super()._buy(a, st, slot=slot)
        from harness.core.actions import ACT
        from ladder_recovery import _NoPurchaseInput
        index = a - ACT["BUY"] if slot is None else slot
        if type(index) is not int or index < 0 or repeats_paid(self, st, index):
            raise RuntimeError("已阻止重复点选未确认的商店卡牌")
        # Reserve this specific listing before entering native input. Submitted,
        # sold and ambiguous failures all consume it, even on a stale re-read.
        copies = getattr(self, "_shop_copies", {})
        quote = copies.get(index)
        ticket = None
        reader = self.reader
        if quote and quote == _quote(st, index) and quote[1] == prior[4]:
            if getattr(reader, "_shop_copy", None) is not None:
                raise RuntimeError("已阻止重复点选未确认的商店卡牌")
            ticket = _CopyPurchase(self, st, prior, copies, index, quote)
            reader._shop_copy = ticket
        copies.pop(index, None)
        try:
            return super()._buy(a, st, slot=slot)
        except _NoPurchaseInput:
            # Only the native no-click trace permits a fresh decision. Never
            # restore a quote invalidated by a rescan or a different turn.
            if (ticket and not ticket.revoked and self._shop_copies is copies and self._unconfirmed_card == prior
                    and self._shop_rescan is None and prior[:2] == (self.state.game, self.state.round)
                    and _original_present(prior, st) and _original_present(prior, self.observed)
                    and _quote(st, index) == quote == _quote(self.observed, index)):
                copies[index] = quote
            raise
        finally:
            if ticket and getattr(reader, "_shop_copy", None) is ticket:
                del reader._shop_copy

    def io_battle(self):
        self._shop_field_scan = self._shop_field_move = None
        self._shop_withdraw = self._shop_field_end = None
        # A verified emergency Ready leaves all three areas dirty for the next round.
        self._shop_rescan = None
        self._shop_refresh = None
        return super().io_battle()
