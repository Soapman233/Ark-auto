"""Joint equipment coupons. Preserve the engine's slot numbers across both picks."""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field
from threading import get_ident
from time import perf_counter

from desktop_reward import _joint_deadline, _joint_chain, claim_page
from desktop_shop_gear import _rack, _worn

NORMAL = "chess_item_4_15_e_a"
ELITE = "chess_item_4_15_e_b"
INVALID = "促销券的装备、候选或已售位置无法核实，未继续选取"
MISSING = "促销券领取后未核实五格装备栏，已暂停，请检查到账情况"


def _require(ok):
    if not ok:
        raise RuntimeError(INVALID)


def active(live):
    return getattr(getattr(live, "_desktop_equip_offer", None), "coupon", None)


def permitted(live, probe):
    e = getattr(live, "_equipment", None)
    if (getattr(getattr(e, "execution", None), "effect", None) != "use_equip_spe_goods_equip"
            and getattr(probe, "item_name", None) != "一次性促销券"):
        return True
    if (e is None or e.replace is not None or len(e.piece.items) >= 2 or live.state.dirty_areas
            or e.slot != probe.item_slot or live.state.holdings_round != live.state.round
            or live.state.pending_equipment_reward is not None or live.state.dirty_rack_slot is not None
            or getattr(live, "_coupon_scan", None) is not None or active(live) is not None):
        return False
    loc = live.track._loc_by_uid(e.item)
    if (not loc or loc["area"] != "temp" or loc["idx"] != e.slot or len(live.track.temp) != 5
            or loc["piece"].id not in (NORMAL, ELITE) or e.execution.effect != "use_equip_spe_goods_equip"):
        return False
    elite = loc["piece"].id == ELITE
    return (not elite or (None in live.track.temp and live.state.shop_level >= 4)) and (
        _joint_deadline(live) - perf_counter() > (16 if elite else 12))


def _own(track):
    return track.to_screen(include_overflow=True)["self"]


def _slots(track):
    if len(track.temp) != 5:
        raise RuntimeError(INVALID)
    return _rack(_own(track))


def _project(track, uid):
    # Do not tell the policy the coupon is still occupying a slot. The real
    # ledger is unchanged until every pick has a matching native receipt.
    shadow = deepcopy(track, {id(track.gd): track.gd})
    _require(shadow.destroy(uid))
    return shadow


@dataclass
class Coupon:
    reward: object
    clock: object
    reader: object
    prior: tuple
    shadow: object
    level: int
    commands: list = field(default_factory=list)
    page: dict = field(default_factory=dict)
    picks: list = field(default_factory=list)
    chain: object = None

    @property
    def total(self):
        return 2 if self.reward.item_id == ELITE else 1

    def check(self, live):
        r = self.reward
        _require(live.clock is self.clock and live.reader is self.reader and r.track is live.track
                 and live.state.shop_level == self.level and not live.state.dirty_areas
                 and _slots(live.track) == self.prior and len(self.commands) == len(self.picks)
                 and len(self.picks) < self.total and live.reader.reward_kind_hint == "item"
                 and getattr(live, "_coupon_scan", None) is None)

    def choices(self, live, shop):
        """Only the exact stable six-slot offer can authorize the second selection."""
        self.check(live)
        slots = shop.get("slots")
        _require(shop.get("rewardPhase") is True and shop.get("rewardPending") is True
                 and not shop.get("levelPreview") and type(shop.get("level")) is int
                 and shop["level"] == self.level and isinstance(slots, list) and 3 <= len(slots) <= 6)
        sold = {p["slot"] for p in self.picks}
        page = {}
        for i, card in enumerate(slots):
            if card is None and self.total == 1:
                continue
            _require(isinstance(card, dict))
            if i in sold:
                _require(card.get("sold") is True and not card.get("id") and card.get("price") is None)
                continue
            if card.get("sold") is True and self.total == 1:
                continue
            ident = card.get("id")
            _require(card.get("sold") is False and card.get("kind") == "item"
                     and type(card.get("price")) is int and card["price"] == 0
                     and isinstance(ident, str) and ident and ident not in page.values())
            rec = live.gd.item(ident)
            _require(rec and rec.get("itemType") == "EQUIP" and rec.get("isGolden") is False)
            page[i] = ident
        _require(len(page) == self.total * 3 - len(sold))
        if self.page:
            _require(page == {i: k for i, k in self.page.items() if i not in sold})
        return page

    def inspect(self, live, view):
        """Supply the compact display list only after validating the full physical row."""
        r = self.reward
        own, match = view["self"], view["match"]
        shop = own["shop"]
        _require(view["config"]["modeId"] == r.turn[1] and match["round"] == r.turn[2]
                 and match.get("stageId") in (None, r.stage) and type(own["funds"]) is int
                 and own["funds"] == r.funds)
        page = self.choices(live, shop)
        slots = [shop["slots"][i] for i in page]
        _require(not shop.get("rewardOffer") or shop["rewardOffer"].get("slots") == slots)
        shop["rewardOffer"] = {"slots": slots}
        return page

    def decide(self, live):
        page = self.inspect(live, live.observed)
        st = live.model_state = live.screen_state(live.observed)
        own = st["self"]
        own["temp"] = _own(self.shadow)["temp"]
        choices = [(i, own["shop"]["slots"][i]) for i in page]
        phase, only, mapping = live.backend.reward_view(st, choices)
        _require(phase == "reward" and mapping == {i: i for i in page})
        live.action, live.row = live.decide(st, phase, only=only)
        slot = live.command["slot"]
        _require(type(slot) is int and slot in page)
        live.reward_slot = slot
        live.offer = own["shop"]["rewardOffer"]["slots"][slot]

    def check_model(self, live, page):
        before = _own(self.shadow)
        for view in (live.model_state, live.row["state"]):
            own = view["self"]
            offers = own["shop"]["rewardOffer"]["slots"]
            _require(own["temp"] == before["temp"] and len(offers) == 6
                     and all((offer is None if i not in page else
                              offer and offer.get("id") == page[i] and offer.get("kind") == "item"
                              and offer.get("sold") is False and type(offer.get("price")) is int
                              and offer["price"] == 0) for i, offer in enumerate(offers)))

    def prepare(self, live, page, expected, cid):
        self.check(live)
        _require(self.inspect(live, live.observed) == page and cid not in self.commands)
        before = _own(self.shadow)
        projected = deepcopy(self.shadow, {id(self.shadow.gd): self.shadow.gd})
        _require(projected._handslot("item") >= 0 and projected._acquire_item(expected["id"]) is not None
                 and _worn(_own(projected)) == _worn(before) and len(_slots(projected)) == 5)
        if len(self.picks) + 1 == self.total:
            _require(Counter(_slots(projected)) != Counter(self.prior))
        if self.picks:
            chain = _joint_chain(live, self.reward.turn)
            _require(chain is self.chain and chain["verified"] and chain["level"] == self.level
                     and chain["commands"] == set(self.commands)
                     and chain["pages"] == [(self.page, self.picks[0]["slot"])])
            chain["verified"] = False
            chain["commands"].add(cid)
            chain["pages"].append((page, expected["slot"]))
        else:
            _require(_joint_chain(live, self.reward.turn) is None)
            self.page = dict(page)
            self.chain = claim_page(live, self.reward.turn, cid, self.level, page, expected["slot"], equipment=True)
        return projected

    def accepted(self, live, cid, expected, projected):
        self.check(live)
        self.shadow = projected
        self.commands.append(cid)
        self.picks.append(dict(expected))
        return dict(pick=len(self.picks), count=self.total, firstCommandId=self.commands[0],
                    offered=[self.page.get(i) for i in range(6)], rackBefore=list(self.prior),
                    predicted=list(_slots(projected)))


def start(live, reward):
    prior = _slots(live.track)
    _require(prior[reward.slot] == reward.item_id and type(live.state.shop_level) is int
             and 1 <= live.state.shop_level <= 6
             and (reward.item_id != ELITE or None in prior and live.state.shop_level >= 4))
    plan = Coupon(reward, live.clock, live.reader, prior, _project(live.track, reward.item), live.state.shop_level)
    plan.check(live)
    return plan


def observe(live, view, key, seconds, previous):
    """Read again at most once on a stale, partial or late page, without pressing anything."""
    plan = active(live)
    r = plan.reward
    _require(key == r.turn and live.state.stage_id == r.stage and not r.sent and type(seconds) is int
             and seconds > 5 and (previous is None or seconds <= previous))
    r.deadline = _joint_deadline(live, r.deadline)
    _require(r.deadline - perf_counter() > 5)
    try:
        plan.inspect(live, view)
    except RuntimeError:
        if previous is not None or r.deadline - perf_counter() <= 7:
            raise
        r.read = True
        return True
    return False


def _verify(live, plan, view, *, applied=False):
    r, s = plan.reward, live.state
    live.guard.check()
    r.deadline = _joint_deadline(live, r.deadline)
    shop = view["self"]["shop"]
    old = list(plan.prior)
    old[r.slot] = None
    if (live._coupon_scan is not plan or live.clock is not plan.clock or live.reader is not plan.reader
            or live.track is not r.track or not plan.chain["verified"] or plan.total != len(plan.commands)
            or (s.game, s.mode_id, s.round) != r.turn[:3] or s.stage_id != r.stage
            or s.clock_round != s.round or s.prep_round != s.round or s.holdings_round != s.round
            or s.shop_level != plan.level or s.reconnecting or s.pending_equipment_reward is not None
            or s.pending_action is not None or s.dirty_rack_slot is not None
            or view is not live.observed or view["config"]["modeId"] != s.mode_id
            or view["match"]["round"] != s.round or view["match"]["stageId"] != r.stage
            or type(view["self"]["funds"]) is not int or view["self"]["funds"] != r.funds
            or shop.get("level") != plan.level or shop.get("rewardPhase") is not False
            or any(shop.get(k) for k in ("rewardPending", "rewardOffer", "levelPreview"))
            or getattr(live, "_joint_reward_chain", None) is not None or r.deadline - perf_counter() <= 5
            or s.dirty_areas != ([] if applied else ["temp"])
            or not applied and list(_slots(live.track)) != old):
        raise RuntimeError(MISSING)


def reconcile(live, view, callback):
    """Use the normal full rack read once. Reject inferred IDs before committing the scan."""
    from harness.screen import holdings
    from desktop_shop_gear import observe as read_rack, checked_commit, check_after, Return
    from desktop_supply_rack import _observer

    plan = live._coupon_scan
    _verify(live, plan, view)
    r = plan.reward
    expected = Counter(i for i in _slots(plan.shadow) if i)
    if expected == Counter(i for i in plan.prior if i):
        raise RuntimeError(MISSING)
    gear = Return((), plan.prior, _worn(_own(plan.shadow)), expected)
    owner = get_ident()
    seen = None

    def check(track, scan, **kwargs):
        nonlocal seen
        if track is not r.track and get_ident() != owner:
            return original(track, scan, **kwargs)
        _verify(live, plan, view)
        if (seen is not None or track is not r.track or get_ident() != owner
                or type(scan.get("round")) is not int or scan["round"] != r.turn[2]
                or scan.get("stageId") != r.stage or type(scan.get("funds")) is not int
                or scan["funds"] != r.funds or scan.get("hand") is not None or scan.get("board") is not None
                or kwargs.get("deploy_cap") != view["self"].get("deployCap")):
            raise RuntimeError(MISSING)
        try:
            seen = read_rack(gear, scan)
        except RuntimeError as exc:
            raise RuntimeError(MISSING) from exc
        return checked_commit(original, track, scan, kwargs, lambda own: check_after(gear, seen, own))

    if not _observer.acquire(blocking=False):
        raise RuntimeError(MISSING)
    try:
        original = holdings.reconcile_holdings
        holdings.reconcile_holdings = check
        try:
            result = callback()
        finally:
            holdings.reconcile_holdings = original
    finally:
        _observer.release()
    _verify(live, plan, view, applied=True)
    if (seen is None or result.get("applied") is False or set(result["reads"]) != {"temp"}
            or result.get("rackSlots") is not None or list(_slots(live.track)) != seen):
        raise RuntimeError(MISSING)
    result["couponReceipt"] = dict(commands=list(plan.commands), round=r.turn[2], stageId=r.stage,
                                   funds=r.funds, rack=seen)
    live._coupon_scan = None
    return result


def _ids(slots, size):
    _require(isinstance(slots, list) and len(slots) == size
             and all(p is None or isinstance(p, str) and p for p in slots))
    return Counter(x for x in slots if x)


def audit(rows):
    """An accepted pick cannot stand in for a second pick or the subsequent physical rack read."""
    from desktop_equipment_reward import COUPON, recorded
    commands = []
    used = set()
    try:
        for row in rows:
            result = row.get("result")
            result = result if isinstance(result, dict) else {}
            decision = row.get("decision")
            if "couponReceipt" in result:
                if not commands:
                    return False
                proof = result["couponReceipt"]
                _require(commands and decision == "holdings refresh" and len(commands) == total
                         and proof["commands"] == commands and proof["stageId"] == stage
                         and type(proof["round"]) is int and proof["round"] == rnd == row["round"]
                         and type(proof["funds"]) is int and proof["funds"] == funds
                         and result.get("rackSlots") is None and set(result["reads"]) == {"temp"}
                         and result.get("applied", True) is True and _ids(proof["rack"], 5) == predicted
                         and predicted != original)
                commands = []
                continue
            if "coupon" not in result and not (decision == "equipment reward" and result.get("effect") == COUPON):
                if commands and (row.get("round") != rnd or decision in (
                        "holdings refresh", "prep", "prep start", "prep cutoff", "equipment reward",
                        "pager reward", "calibration", "recruitment reward")):
                    return False
                continue
            _require(decision == "equipment reward" and result["effect"] == COUPON and recorded(row))
            record, receipt, cid = result["coupon"], result["receipt"], row["commandId"]
            item, slot = result["itemId"], receipt["slot"]
            view = row["state"]
            key = (result["item"], result["target"], result["targetId"], item, result["rackSlot"],
                   view["config"]["modeId"], view["match"]["stageId"], row["round"],
                   receipt["shopLevel"], receipt["fundsBefore"], record["rackBefore"], record["offered"])
            _require(isinstance(cid, str) and cid and cid not in used)
            if not commands:
                total = 2 if item == ELITE else 1
                offered = _ids(record["offered"], 6)
                _require(len(offered) == total * 3 and max(offered.values()) == 1)
                original = _ids(record["rackBefore"], 5)
                _require(record["rackBefore"][result["rackSlot"]] == item)
                predicted = original.copy()
                predicted.subtract([item])
                predicted = +predicted
                slots = record["offered"].copy()
                first, stage, rnd, funds = key, key[6], key[7], key[9]
            _require(key == first and type(record["count"]) is int and record["count"] == total
                     and type(record["pick"]) is int and record["pick"] == len(commands)+1 <= total
                     and slots[slot] == receipt["id"] and stage and rnd == row["round"])
            own = view["self"]
            _require(Counter(i for i in _rack(own) if i) == predicted and sum(predicted.values()) < 5)
            offers = own["shop"]["rewardOffer"]["slots"]
            _require(len(offers) == 6 and [o["id"] if o else None for o in offers] == slots)
            slots[slot] = None
            commands.append(cid)
            used.add(cid)
            _require(record["firstCommandId"] == commands[0])
            after = _ids(record["predicted"], 5)
            direct = predicted + Counter([receipt["id"]])
            if after != direct:
                # A visible merge or fusion must consume one old rack item and yield one new item.
                _require(sum((predicted-after).values()) == sum((after-predicted).values()) == 1)
            predicted = after
        return not commands
    except (RuntimeError, KeyError, ValueError, TypeError, IndexError, AttributeError):
        return False
