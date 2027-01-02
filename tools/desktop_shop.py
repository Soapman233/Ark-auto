"""Verify the card, phase and funds on each joint purchase frame.

The N17 failure had an equipment prediction in a calibrated operator slot.
Never change the policy's order, issue input, or retry a purchase here.
"""

from copy import copy
from functools import wraps
import json
from math import isfinite
from time import perf_counter
from desktop_shop_gate import blocked


_POPUP = "Desktop.VerifyShopPopup"
_BLOCKED = "Desktop.ShopBlocked"
_CLOSED = "Desktop.BuyWindowClosed"
_CAPACITY = "Desktop.OperatorFull"
_NAME = "Desktop.OperatorNameUnverified"
_PENDING = "Desktop.PriorPurchase"
_HAND = "Desktop.HandUnavailable"


def _joint(reader):
    return (getattr(reader, "mode_id_hint", None) or "").startswith("mode_multi_")


def _operator_identity(order, frame, position):
    """Only the unobscured pre-click frame can corroborate a paid portrait."""
    if not _joint(order.reader) or position["kind"] != "chess":
        return True
    from ark_shop_name import inspect_name
    check = inspect_name(order.reader, frame, position, order.expected_id, slot=order.slot)
    if check.ok:
        return True
    order._name_blocked = order._shop_blocked = True
    order._name_reason = check.reason
    ticket = getattr(order, "_shop_copy", None)
    if ticket is not None:
        ticket.revoked = True
    return False


def _prompt_clear(shop, order, context, image, selected=None):
    """Require no prompt before selection, or only the chosen column on confirmation."""
    if getattr(image, "shape", None) != (720, 1280, 3):
        return False
    try:
        layouts = order.reader.slots["shop"]["layouts"]
        centers = {tuple(p["center"]) for layout in layouts.values() for p in layout}
        # The native shop API also runs without a desktop session. Infer the
        # calibrated row then reject any disagreement with a bound device.
        rows = {y for _, y in centers}
        if not rows or not (rows <= {617, 620} or rows <= {625, 628}):
            return False
        pc = rows <= {625, 628}
        owner = getattr(order, "_shop_owner", None)
        if owner is not None and owner.guard.pc is not pc:
            return False
        dy = 87 if pc else 95
        if selected is not None:
            sx, sy = selected["center"]
            if (sx, sy) not in centers:
                return False
        found = False
        for x, y in centers:
            if (type(x) is not int or type(y) is not int or not 50 <= x <= 1230
                    or not 0 <= y <= 720 - dy - 4):
                return False
            # A green channel match is only a prefilter for the native ColorMatch.
            if (image[y+dy:y+dy+4, x-50:x+50, 1] >= 190).sum() < 300:
                continue
            result = shop.Frame(context, image).node(
                "InScene.PurchaseConfirmation", roi=[x-50, y+dy, 100, 4], roi_offset=[0, 0, 0, 0])
            if result is None or type(result.hit) is not bool:
                return False
            if result.hit:
                # Levels 1/2 and 4 have slightly different centers for one column.
                if selected is None or abs(x - sx) > 4 or abs(y - sy) > 3:
                    return False
                found = True
        return found == (selected is not None)
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, RuntimeError):
        return False


def _capacity_veto(order, image):
    """This is only a veto. It cannot prove a free slot, a merge or a purchase."""
    if (order.reward_kind is not None or not _joint(order.reader)
            or order.reader.offer_kinds.get(order.expected_id) != "chess"):
        return False
    if getattr(order, "_operator_full", False) is True:
        return True
    from desktop_capacity_notice import position
    if position(image) is None:
        return False
    order._operator_full = order._shop_blocked = True
    ticket = getattr(order, "_shop_copy", None)
    if ticket is not None:
        ticket.revoked = True
    return True


def _time_available(order, deadline):
    """A fresh clock may shorten an order, never lower its original Ready reserve."""
    owner = getattr(order, "_shop_owner", None)
    proof = getattr(order, "_paid_window", None)
    if proof is not None or (getattr(owner, "clock", None) is not None
            and hasattr(order, "reward_kind") and order.reward_kind is None):
        from desktop_shop_window import BuyWindow
        allowed = isinstance(proof, BuyWindow) and proof.valid(owner, deadline, perf_counter)
        if not allowed:
            order._buy_window_closed = True
        return allowed
    return deadline - perf_counter() > 3


def _shop_window(order, frame, popup):
    """Only the current HUD and the current order can authorize a shop input."""
    from desktop_recovery import _joint_mode
    if getattr(order, "_shop_blocked", False):
        return False
    started = getattr(order, "_shop_started", None)
    if started is None:
        started = perf_counter()
    mode = order.reader.mode_id_hint
    try:
        _joint_mode(frame, mode)
        clock = frame.text("Screen.PrepSeconds", min_score=.95)
        if not isinstance(clock,str) or not clock.isascii() or not clock.isdecimal() or len(clock)>3:
            raise ValueError("Missing shop countdown")
        seconds = int(clock)
        previous = getattr(order, "_shop_clock", None)
        if (not 3 < seconds <= 215 or (popup and previous is None)
                or (previous and (previous[0] != mode or seconds > previous[1]))):
            raise ValueError("Stale shop countdown")
        deadline = started + seconds
        if previous:
            deadline = min(deadline, previous[2])
        owner = getattr(order, "_shop_owner", None)
        if owner is not None:
            owner.guard.check()
            local = owner.prep_deadline()
            if (owner.reader is not order.reader or owner.state.mode_id != mode
                    or owner.state.round != order.expected_round
                    or type(local) not in (int, float) or not isfinite(local)):
                raise ValueError("Shop session changed")
            limit = owner.gd.mode["rounds"].get(str(order.expected_round),{}).get("prepTime")
            if type(limit) is not int or seconds > limit:
                raise ValueError("Shop countdown exceeds round duration")
            deadline = min(deadline, local)
        order._shop_clock = mode, seconds, deadline
        if not _time_available(order, deadline):
            raise ValueError("Shop countdown expired")
        return True
    except (RuntimeError, ValueError):
        # A later frame in the same native task must not revive this order.
        order._shop_blocked = True
        return False


def _joint_target(shop, order, frame, current_round, level, funds, position, *, popup=False):
    ticket = getattr(order, "_shop_copy", None)
    if ticket is None:
        return _joint_offer(shop, order, frame, current_round, level, funds, position, popup)
    try:
        if (ticket.matches(order, level, funds)
                and _joint_offer(shop, order, frame, current_round, level, funds, position, popup)
                and _original_offer(shop, order.reader, frame, level, position, ticket)):
            return True
    except (KeyError, AttributeError, IndexError, TypeError, ValueError, RuntimeError):
        pass
    # No retry on this task, including a clean frame after an ambiguous read.
    ticket.revoked = order._shop_blocked = True
    return False


def _original_offer(shop, reader, frame, level, target, ticket):
    """Independently verify the unresolved slot on this same selection or popup frame."""
    mode = reader.read_mode(frame)
    positions = reader.shop_positions(mode, level)
    origin, = [p for p in positions if p["engineIndex"] == ticket.prior[3]]
    chosen, = [p for p in positions if p["engineIndex"] == ticket.slot]
    if (chosen != target or origin["screenIndex"] == target["screenIndex"]
            or origin["kind"] != ticket.original[0] or not origin.get("soldROI")
            or shop.shop_confirm_box(frame, origin)):
        return False
    name = _text(frame.rows("Screen.ShopCardName", roi=origin["nameROI"]))
    choices = reader.offer_names.get(name, ())
    # The native reader may substitute a catalog price. Require the visible badge.
    if (not name or len(choices) != 1 or choices[0][0] != ticket.original[1]
            or _text(frame.rows("Screen.ShopCardPrice", roi=origin["priceROI"])) != str(ticket.original[2])):
        return False
    card = reader.read_shop_slot(frame, origin, paid_mode=mode)
    return bool(card and card.get("sold") is False and type(card.get("price")) is int
                and (card.get("kind"), card.get("id"), card["price"]) == ticket.original)


def _joint_offer(shop, order, frame, current_round, level, funds, position, popup):
    # Native shop_status may substitute the expected round and a cached level.
    # Require the HUD itself before opening any joint card.
    reward = order.reward_kind is not None
    price = order.expected_price
    if (type(current_round) is not int or current_round != order.expected_round
            or type(funds) is not int or type(price) is not int or not 0 <= price <= funds
            or shop.shop_reward_phase(frame) is not reward
            or shop.shop_status(frame) != (current_round, level, funds)
            or frame.hit("Shop.ConfirmLevelText")
            or (not popup and blocked(frame, order))):
        return False
    # A dim, unaffordable card can still have a perfectly recognizable face.
    # The normal classifier uses a catalog price; check the badge separately.
    rows = frame.rows("Screen.ShopCardPrice", roi=position["priceROI"])
    seen = _text(rows)
    if not _shop_window(order, frame, popup):
        return False
    if reward:
        # An unreadable price is not evidence that the badge was absent.
        return price == 0 and (not rows or seen == "0")
    return seen == str(price)


def _popup(shop, native, order, frame):
    """Bind the confirmation to the single offer opened by this task."""
    if getattr(order, "_shop_blocked", False) is True:
        return None
    selected = getattr(order, "_joint_selection", None)
    if not selected or selected[0] != order.reader.mode_id_hint or not _joint(order.reader):
        return None
    _, purchase, position = selected
    if not _joint_target(shop, order, frame, purchase["round"], purchase["shopLevel"],
                         purchase["fundsBefore"], position, popup=True):
        return None
    # This is only an identity check, not a second selection. The original
    # recognizer checks the "确认购买" text and the card under that popup.
    current = native.target(order, frame, purchase["round"], purchase["shopLevel"],
                            purchase["fundsBefore"], pending=True)
    if (current is None or current.detail.get("position") != position
            or current.detail.get("purchase") != dict(purchase, pendingConfirmation=True)):
        return None
    if order.reward_kind is None:
        from desktop_shop_debit import current_purchase
        if not current_purchase(order,current.detail["purchase"],popup=True):
            order._shop_blocked = True
            return None
    order._joint_selection = None
    return current


def _text(rows):
    if len(rows) == 1 and rows[0].score >= .95:
        return "".join(rows[0].text.split())
    return None


def _matches(frame, reader, position, key, price):
    """Require two distinct name crops, a unique catalog key and the visible price."""
    name = _text(frame.rows("Screen.ShopCardName", roi=position["nameROI"]))
    choices = reader.offer_names.get(name, ())
    if not name or len(choices) != 1 or choices[0][0] != key:
        return False
    x, y, width, height = position["nameROI"]
    dx, dy, extra, span = frame.attach("Shop.ConfirmBuyText")["aroundName"]
    rows = frame.rows("Shop.ConfirmBuyText", roi=[x+dx, y+dy, width+extra, span],
                      fallback_unfiltered=True)
    # This crop also includes the bond above the operator's name.
    names = []
    for row in rows:
        left, top, w, h = row.box
        if x <= left + w/2 < x+width and y <= top + h/2 < y+height:
            names.append(row)
    return (_text(names) == name
            and _text(frame.rows("Screen.ShopCardPrice", roi=position["priceROI"])) == str(price))


def _install(shop):
    native = shop.BuyRecognition
    if getattr(native, "_desktop_shop", False) is True:
        return

    class Confirmation:
        def analyze(self, context, argv):
            if getattr(self, "_copy_closed", False):
                return None
            kind = json.loads(argv.custom_recognition_param)
            if kind == _PENDING:
                if getattr(self,"_prior_popup",False) is True:
                    return (0,0,1,1)
                return None
            if kind == _HAND:
                return (0,0,1,1) if getattr(self,"_hand_blocked",False) is True else None
            if kind == _NAME:
                if (getattr(self, "_name_blocked", False) is True and self.reward_kind is None
                        and getattr(self, "_shop_blocked", False) is True
                        and not getattr(self, "_joint_selection", None)):
                    return (0, 0, 1, 1)
                return None
            if kind == _CAPACITY:
                if (getattr(self, "_operator_full", False) is True
                        and not getattr(self, "_joint_selection", None)):
                    return (0, 0, 1, 1)
                return None
            if kind == _CLOSED:
                if (getattr(self, "_buy_window_closed", False) is True
                        and getattr(self, "_shop_blocked", False) is True
                        and self.reward_kind is None and not getattr(self, "_joint_selection", None)):
                    return (0, 0, 1, 1)
                return None
            if kind == _BLOCKED:
                # Only a permanently revoked order gets a passive StopTask.
                # Missing text, a slow popup or a mismatched card still wait.
                if (getattr(self, "_joint_selection", None) and
                        (getattr(self, "_shop_blocked", False) is True or _capacity_veto(self, argv.image))):
                    return (0, 0, 1, 1)
                return None
            if getattr(self, "_shop_owner", None) is not None and not _joint(self.reader):
                self._shop_blocked = True
                return None
            if kind in (_POPUP, "target") and _joint(self.reader):
                self._shop_started = perf_counter()
                if _capacity_veto(self, argv.image):
                    return None
                if kind == "target" and not _prompt_clear(shop, self, context, argv.image):
                    self._prior_popup = self._shop_blocked = True
                    return None
                if kind == _POPUP:
                    selected = getattr(self, "_joint_selection", None)
                    if not selected or not _prompt_clear(shop, self, context, argv.image, selected[2]):
                        # Preserve the paid selection for the native ShopBlocked
                        # trace. It already sent one click and cannot be retried.
                        self._shop_blocked = True
                        if self.reward_kind is not None:
                            self._prompt_conflict = True
                        return None
            if kind == _POPUP:
                if argv.image.shape != (720, 1280, 3):
                    return None
                result = _popup(shop, native, self, shop.Frame(context, argv.image))
            else:
                result = super().analyze(context, argv)
            if (result is not None and kind=="target" and _joint(self.reader)
                    and getattr(self,"reward_kind",None) is None):
                from desktop_shop_hand import selection
                try:
                    accepted = selection(self,result.detail["purchase"],argv.image)
                except Exception as exc:
                    self._hand_error = exc
                    accepted = False
                if not accepted:
                    self._hand_blocked = self._shop_blocked = True
                    return None
            if result is not None and kind in (_POPUP, "target") and _joint(self.reader):
                window = getattr(self, "_shop_clock", None)
                if (not window or window[0] != self.reader.mode_id_hint or
                        not _time_available(self, window[2]) or getattr(self, "_shop_blocked", False)):
                    self._shop_blocked = True
                    return None
            if kind == "target" and result is not None and _joint(self.reader):
                self._joint_selection = (self.reader.mode_id_hint, dict(result.detail["purchase"]),
                                         dict(result.detail["position"]))
            return result

    class CheckedBuy(Confirmation, native):
        _desktop_shop = True
        _matched = False
        _reconciled = False

        def target(self, frame, current_round, level, funds, *, pending=False, sold=False):
            if _joint(self.reader) and (not self.expected_id or self.reward_kind is not None):
                return None
            if sold or self.reward_kind is not None or self.expected_id is None:
                return super().target(frame, current_round, level, funds, pending=pending, sold=sold)
            if self._reconciled or (self.expected_round is not None and self.expected_round != current_round):
                return None
            reader = self.reader
            mode = reader.read_mode(frame)
            positions = reader.shop_positions(mode, level)
            chosen = [p for p in positions if p["engineIndex"] == self.slot]
            if len(chosen) != 1:
                return None
            pos = chosen[0]
            if _joint(reader) and (pending or self._matched or not _joint_target(
                    shop, self, frame, current_round, level, funds, pos)):
                return None
            # A prior observation can itself be the false positive. Never
            # authorize an item in an operator slot, even with a matching ID.
            if pos.get("kind") != reader.offer_kinds.get(self.expected_id):
                return None
            result = super().target(frame, current_round, level, funds, pending=pending)
            if result is not None:
                if not _operator_identity(self, frame, pos):
                    return None
                self._matched = True
                return result

            # No correction on confirm/reopen, a sold offer, a reward screen,
            # missing HUD data, or when the level was inferred from a stale hint.
            if (pending or self._matched or pos.get("kind") != "chess"
                    or type(self.expected_round) is not int or type(self.expected_price) is not int
                    or type(funds) is not int or not 0 < self.expected_price <= funds
                    or shop.shop_reward_phase(frame) is not False
                    or shop.shop_status(frame) != (self.expected_round, level, funds)
                    or frame.scene() != "preparation"
                    or frame.hit("Shop.DismissibleDetails") or shop.shop_confirm_box(frame, pos)):
                return None
            actual = reader.read_shop_slot(frame, pos, paid_mode=mode)
            # Wrong or sold operators never qualify for correction. Only a
            # potential item misread needs a second, unmodified obstruction
            # check before reading its name or authorizing the purchase.
            if (not actual or actual["sold"] or actual["kind"] != "item"
                    or frame.hit("Scene.Obstruction")
                    or not _matches(frame, reader, pos, self.expected_id, self.expected_price)):
                return None
            # Re-use native slot, phase, sold, ID, price and balance checks.
            # Disable the portrait classifier on this private reader only.
            ocr = copy(reader)
            ocr.face_keys = {}
            check = native(ocr, self.slot, self.expected_id, self.expected_price, self.expected_round)
            result = check.target(frame, current_round, level, funds)
            if result is not None and not _operator_identity(self, frame, pos):
                return None
            self._reconciled = result is not None
            return result

    shop.BuyRecognition = CheckedBuy
    if not hasattr(shop, "RewardRecognition"):
        return

    # The native RewardRecognition already inherited the unpatched class.
    class CheckedReward(Confirmation, shop.RewardRecognition):
        _matched = False

        def target(self, frame, current_round, level, funds, *, pending=False, sold=False):
            if _joint(self.reader):
                if pending or sold or self._matched or not self.expected_id:
                    return None
                mode = self.reader.read_mode(frame)
                positions = [p for p in self.reader.shop_positions(mode, level) if p["engineIndex"] == self.slot]
                if len(positions) != 1 or not _joint_target(
                        shop, self, frame, current_round, level, funds, positions[0]):
                    return None
            result = super().target(frame, current_round, level, funds, pending=pending, sold=sold)
            if result is not None:
                self._matched = True
            return result

    shop.RewardRecognition = CheckedReward

    task = shop.run_task

    @wraps(task)
    def guarded_task(tasker, entry, override=None):
        order = joint_order(tasker) if entry == "Shop.Buy" else None
        owner = getattr(getattr(tasker,"screen_recognizers",None),"desktop_wait_owner",None)
        if owner is not None and entry.startswith("Shop.RequestUpgrade."):
            from desktop_shop_level import level_task
            return level_task(owner, task, tasker, entry, override)
        if entry == "Shop.RequestRefresh" and owner is not None:
            from desktop_shop_recovery import refresh_task
            return refresh_task(owner, task, tasker, entry, override)
        if entry == "Shop.Buy" and owner is not None and order is None:
            raise RuntimeError("未能绑定本局多人选卡任务，已停止接管")
        if order is not None:
            # Native BuyPopup otherwise clicks any green confirmation strip in
            # the same column, including another round's card or a paid offer
            # after a free reward. Preserve both native checks and click limits.
            override = {**(override or {}),
                        "Shop.Buy": {**(override or {}).get("Shop.Buy", {}),
                                     "anchor": {"Scene.ShopFirst": "Shop.BuySlot",
                                                "Scene.ShopSecond": _CAPACITY}},
                        _CAPACITY: dict(recognition="Custom", custom_recognition="ArkShopBuy",
                                        custom_recognition_param=_CAPACITY, action="StopTask",
                                        pre_delay=0, post_delay=0, max_hit=1),
                        "Scene.ReopenPurchase": {"enabled": False},
                        "Scene.ConfirmPurchase": {"enabled": False},
                        "Shop.BuySlot": {**(override or {}).get("Shop.BuySlot", {}),
                                         "next": ["Shop.BuyPopup", _BLOCKED]},
                        "Shop.BuyPopup": {"recognition": "And", "all_of": [
                            "InScene.PurchaseConfirmation", "Shop.Expanded", _POPUP]},
                        _BLOCKED: dict(recognition="Custom", custom_recognition="ArkShopBuy",
                                       custom_recognition_param=_BLOCKED, action="StopTask",
                                       pre_delay=0, post_delay=0, max_hit=1),
                        _POPUP: {"recognition": "Custom", "custom_recognition": "ArkShopBuy",
                                 "custom_recognition_param": _POPUP}}
            # Exit passively before generic detail dismissal for paid and free offers.
            paid = getattr(order, "reward_kind", None) is None
            override["Scene.ShopChoice"] = {"next":[
                "[Anchor]Scene.ShopFirst","[Anchor]Scene.ShopSecond",_PENDING,*([_NAME,_HAND,_CLOSED] if paid else []),
                "Shop.SlotSold","Scene.ActionBoundary","[JumpBack]Scene.CloseMatchInfo",
                "[JumpBack]Scene.CloseEnemyPreview","[JumpBack]Scene.CloseEquipmentFull",
                "[JumpBack]Scene.CloseOperator","[JumpBack]Scene.CloseBond","[JumpBack]Scene.OpenRack"]}
            override[_PENDING] = dict(recognition="Custom",custom_recognition="ArkShopBuy",
                                      custom_recognition_param=_PENDING,action="StopTask",
                                      pre_delay=0,post_delay=0,max_hit=1)
            if paid:
                override[_NAME] = dict(override[_PENDING],custom_recognition_param=_NAME)
                override[_HAND] = dict(override[_PENDING],custom_recognition_param=_HAND)
                override[_CLOSED] = dict(override[_PENDING],custom_recognition_param=_CLOSED)
            ticket = getattr(order.reader, "_shop_copy", None)
            if ticket is not None:
                if ticket.order is not None:
                    raise RuntimeError("已阻止重复点选未确认的商店卡牌")
                ticket.order = order
                order._shop_copy = ticket
            order._shop_owner = owner
            order._paid_window = getattr(owner, "_desktop_buy_budget", None) if paid else None
            try:
                result = task(tasker, entry, override)
                if getattr(order,"_hand_blocked",False) is True:
                    raise RuntimeError("购买前无法核实预计的手牌空格，未提交交易") from getattr(order,"_hand_error",None)
                if getattr(order,"_prior_popup",False) is True and getattr(result,"last",None)==_PENDING:
                    if paid:
                        raise RuntimeError("商店已有待确认的购买，未点击或关闭，请手动核对")
                    raise RuntimeError("商店存在待确认提示或格位不清，未点击或关闭，请手动核对")
                if getattr(order, "_prompt_conflict", False) is True:
                    raise RuntimeError("无法核实唯一的奖励确认位置，未提交，请手动核对")
                window = getattr(order, "_shop_clock", None)
                if (owner is not None and window and owner.state.mode_id == window[0]
                        and owner.state.round == order.expected_round):
                    # Carry a shorter HUD budget into subsequent actions on the
                    # caller thread, never save state from a Maa callback.
                    now = perf_counter()
                    owner.start_prep_timer(order.expected_round, now, max(0, window[2]-now))
                return result
            finally:
                order._paid_window = None
                order._shop_owner = None
                if ticket is not None:
                    # _shop_blocked is evidence of an actual rejected recognition.
                    # A normal return or a timeout does not establish that fact.
                    order._copy_closed = True
                    del order._shop_copy
        return task(tasker, entry, override)

    shop.run_task = guarded_task


def joint_order(tasker):
    # run_purchase binds this native recognizer around the synchronous Shop.Buy
    # call. No process-wide "last purchase" is safe for multiple taskers.
    session = getattr(tasker, "screen_recognizers", None)
    bindings = getattr(session, "_recognizers", {})
    order = getattr(bindings.get("ArkShopBuy"), "active", None)
    if order is not None and _joint(order.reader):
        return order
    return None


def clear_paid_shop(live, purchase):
    """Check a fresh expanded shop and reject any pending confirmation."""
    from harness.screen import shop
    from harness.screen.native import Frame
    from harness.screen.session import run, task_recognition
    from maa.custom_recognition import CustomRecognition
    from desktop_recovery import _joint_mode

    class Inspect(CustomRecognition):
        def analyze(self, context, argv):
            frame = Frame(context, argv.image)
            mode = live.reader.mode_id_hint
            if not _joint(live.reader) or getattr(getattr(live,"state",None),"mode_id",mode) != mode:
                return None
            try:
                _joint_mode(frame, mode)
            except RuntimeError:
                return None
            level = purchase["shopLevel"]
            if (shop.shop_status(frame) != (purchase["round"], level, purchase["fundsBefore"])
                    or shop.shop_reward_phase(frame) is not False
                    or frame.scene() != "preparation" or frame.hit("Scene.Obstruction")
                    or frame.hit("Shop.DismissibleDetails")):
                return None
            positions = live.reader.shop_positions(live.reader.read_mode(frame), level)
            if not positions or len([p for p in positions if p["engineIndex"] == purchase["slot"]]) != 1:
                return None
            for pos in positions:
                x, y = pos["center"]
                if (shop.shop_confirm_box(frame, pos)
                        or frame.hit("InScene.PurchaseConfirmation", roi=[x-50, y+95, 100, 4],
                                     roi_offset=[0, 0, 0, 0])):
                    return None
            return (0, 0, 1, 1)

    entry, check = "Desktop.ShopInspect", "Desktop.ShopClear"
    with task_recognition(live.tasker, "ArkReadScreen", Inspect()):
        job = run(live.tasker, entry, {
            entry: dict(next=[check], timeout=0, post_delay=0),
            check: dict(recognition="Custom", custom_recognition="ArkReadScreen", post_delay=0)})
    return job.finished(check)


def install():
    from harness.screen import shop
    _install(shop)
