"""Reconcile one selected shop card after a missing confirmation in joint mode.

Only the original one-tap native trace may enter here. A vanished panel is
neither a purchase receipt nor evidence that an operator joined the roster.
"""
from copy import copy

from desktop_rescan_budget import full_window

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
    first = _frame(live, guard)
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
    live.clock.clear_pending()
    live._refresh_base = live._inventory_verified = live._collapsed = None
    live.reader.preparation_frame = (None, None)
    live._shop_open = False
    live.mark_holdings_dirty("board", "hand", "temp")
    live.save()
    window = full_window(live)
    result = dict(reason=key[-1], command=live.command, selected=purchase, slotMap=mapping,
                  inputReplayed=False, confirmationSent=False, verifiedBoard=verified, fullWindow=window)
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


def repeats_paid(live, view, index):
    prior = getattr(live, "_unconfirmed_card", None)
    if not prior or type(index) is not int:
        return False
    shop = view["self"]["shop"]
    cards = shop.get("slots") or []
    card = (cards[index] if 0 <= index < len(cards) else None) or {}
    return prior == (live.state.game, live.state.round, shop.get("level"), index,
                     card.get("id"), card.get("price"))


class ShopRecovery:
    """Keep a stale roster out of the policy until the native ledger commits."""
    _shop_rescan = None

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
        result = super().io_read(entry)
        self._check_shop_rescan(self.observed)
        return result

    def refresh_holdings(self, s, board, **kwargs):
        if self._shop_rescan is None:
            return super().refresh_holdings(s, board, **kwargs)
        self.guard.check()
        self._check_shop_rescan(s)
        from desktop_recovery import _remaining
        if _remaining(self, self.guard.check) <= full_window(self)["reserveSec"]:
            raise RuntimeError("商店恢复时剩余时间不足以重读，请手动接管")
        # force clears the native same-round identity/review cache, including
        # the pre-merge pair of operators. A full roster is rebuilt atomically.
        kwargs["force"] = True
        kwargs.pop("read_plan", None)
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
        result["shopReconciled"] = True
        self._shop_rescan = None
        return result

    def io_decide(self):
        if self._shop_rescan is not None:
            raise RuntimeError("商店恢复尚未完成，已阻止使用旧阵容")
        result = super().io_decide()
        if (self.command.get("name") in ("buy", "g.buy")
                and repeats_paid(self, self.model_state, self.command.get("slot"))):
            own, rnd = self.model_state["self"], self.state.round
            count = self.track.deployed_chess_count()
            if (not count or not _context(self, False) or self.state.dirty_areas
                    or own.get("canReady") is not True or own.get("deployCount") != count
                    or self.observed["self"].get("deployCount") != count
                    or self.observed["self"].get("canReady") is not True
                    or self.model_state["match"]["round"] != rnd):
                raise RuntimeError("已阻止重复购卡，请手动检查部署")
            self.guard.check()
            self.state.check_prep_time("duplicate card")
            self.clock.clear_pending()
            self.replace_command("shop-guard", {"name":"ready"}, None, "ready")
        return result

    def _buy(self, a, st, *, slot=None):
        if self._shop_rescan is not None or getattr(self, "_unconfirmed_card", None):
            from harness.core.actions import ACT
            if self._shop_rescan is not None or repeats_paid(self, st, a - ACT["BUY"] if slot is None else slot):
                raise RuntimeError("已阻止重复点选未确认的商店卡牌")
        return super()._buy(a, st, slot=slot)

    def io_battle(self):
        # A verified emergency Ready leaves all three areas dirty for the next round.
        self._shop_rescan = None
        return super().io_battle()
