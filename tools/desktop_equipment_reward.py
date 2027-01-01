"""Joint equipment rewards. A paid shop is not evidence of a completed free pick."""
from dataclasses import dataclass
from time import perf_counter

from desktop_reward import _identity, _joint_deadline, _joint_page, claim_page

BEACON = "equip_tier_recr_gift"
PAGER = "use_equip_spe_goods_first_bond"
COUPON = "use_equip_spe_goods_equip"
KINDS = {BEACON: "chess", PAGER: "chess", COUPON: "item"}
ITEMS = {"chess_item_5_02_e_a": BEACON, "chess_item_4_01_e_a": PAGER,
         "chess_item_4_15_e_a": COUPON, "chess_item_4_15_e_b": COUPON}
ERROR = "装备奖励与本次操作不符，已暂停，请核对装备、干员及奖励页，勿重复领取"


@dataclass
class _Reward:
    turn: tuple
    stage: str
    deadline: float
    track: object
    pending: dict
    item: int
    target: int
    slot: int
    effect: str
    item_id: str
    target_id: str
    funds: int
    read: bool = False
    sent: bool = False
    coupon: object = None


def _require(ok):
    if not ok:
        raise RuntimeError(ERROR)


def _positive(n):
    return type(n) is int and n > 0


def _pick_window(reward):
    plan = reward.coupon
    if plan:
        minimum = 10 if plan.total == 2 and not plan.picks else 7
        if not reward.deadline - perf_counter() > minimum:
            raise RuntimeError("促销券选取余时不足，本次未提交，请核对奖励页并及时就绪")


def _matches(record, expected):
    return isinstance(record, dict) and all(
        type(record.get(k)) is type(v) and record[k] == v for k, v in expected.items())


def _bound(live, reward, identity, *, sent=False):
    live.guard.check()
    state = live.state
    _require(isinstance(reward, _Reward) and live._desktop_equip_offer is reward
             and reward.sent is sent and reward.turn == identity(live)
             and reward.stage == state.stage_id and bool(reward.stage) and live.track is reward.track
             and reward.pending is state.pending_equipment_reward and reward.effect in KINDS
             and _matches(reward.pending, dict(item=reward.item, target=reward.target, rackSlot=reward.slot,
                                              kind=KINDS[reward.effect], effect=reward.effect)))
    source, target = (live.track._loc_by_uid(uid) for uid in (reward.item, reward.target))
    _require(source and source["area"] == "temp" and type(source["idx"]) is int
             and source["idx"] == reward.slot and source["piece"].id == reward.item_id
             and source["piece"].kind == "item" and target and target["area"] in ("hand", "board")
             and target["piece"].kind == "chess" and target["piece"].id == reward.target_id)
    reward.deadline = _joint_deadline(live, reward.deadline)
    if not reward.deadline - perf_counter() > 3:
        raise RuntimeError("装备奖励余时不足，已暂停，请核对领取进度并及时就绪，勿重复领取")


def remember(live, identity):
    """Retain the actual drag binding in this session only. Never reconstruct it from a paid shop."""
    e = live._equipment
    turn = identity(live)
    before = e.receipt.get("before") or {}
    funds = before.get("funds")
    _require(getattr(live, "_desktop_equip_offer", None) is None and _positive(e.item)
             and _positive(e.piece.uid) and e.item != e.piece.uid and e.rnd == turn[2]
             and type(e.slot) is int and 0 <= e.slot < 5 and type(funds) is int and funds >= 0
             and _matches(before, dict(round=e.rnd)) and _matches(e.receipt, dict(itemSlot=e.slot)))
    loc = live.track._loc_by_uid(e.item)
    _require(loc and live.name(loc["piece"].id) == e.receipt.get("name")
             and ITEMS.get(loc["piece"].id) == e.execution.effect)
    reward = _Reward(turn, live.state.stage_id, _joint_deadline(live), live.track,
                     live.state.pending_equipment_reward, e.item, e.piece.uid, e.slot,
                     e.execution.effect, loc["piece"].id, e.piece.id, funds)
    live._desktop_equip_offer = reward
    _bound(live, reward, identity)
    if reward.effect == COUPON:
        from desktop_coupon import start
        reward.coupon = start(live, reward)


def _page(live, reward):
    view = live.observed
    own = view["self"]
    shop = own["shop"]
    kind = KINDS[reward.effect]
    _require(view["config"]["modeId"] == reward.turn[1] and _matches(view["match"], dict(round=reward.turn[2]))
             and view["match"].get("stageId") in (None, reward.stage)
             and _matches(own, dict(funds=reward.funds)) and _positive(shop.get("level"))
             and live.facts.get("equipmentReward") is True and live.facts.get("rewardKind") == kind
             and live.facts.get("rewardEffect") == reward.effect)
    page = (reward.coupon.inspect(live, view) if reward.coupon else _joint_page(shop, kind=kind))
    _require(page and all(_matches(shop["slots"][slot], dict(kind=kind, price=0, sold=False))
                          for slot in page))
    return page


def read_offer(live, identity):
    """Poll only the reward recognizer. Do not use navigation, dismiss panels or repeat the drag."""
    from harness.screen.native import completed_data
    from harness.screen.session import run, task_recognition
    from harness.screen.shop import ShopRewardObservation
    reward = getattr(live, "_desktop_equip_offer", None)
    _bound(live, reward, identity)
    _require(not reward.coupon and not reward.read and reward.deadline - perf_counter() > 7)
    reward.read = True
    probe = ShopRewardObservation(live.reader, live.observed, live.gd.mode, KINDS[reward.effect])
    entry = "Desktop.WaitEquipmentOffer"
    with task_recognition(live.tasker, "ArkReadScreen", probe):
        job = run(live.tasker, entry, {
            entry: dict(action="DoNothing", next=["Shop.RewardObservation"], timeout=1200,
                        rate_limit=150, pre_delay=0, post_delay=0),
            "Shop.RewardObservation": dict(action="DoNothing", next=[], pre_delay=0, post_delay=0, max_hit=1)
        })
    _bound(live, reward, identity)
    result = completed_data(job.nodes, "Shop.RewardObservation")
    if not job.finished("Shop.RewardObservation") or not result or not result.get("state"):
        raise RuntimeError("未看到本次装备的免费奖励页，未扣除装备或干员，请手动核对")
    live.observed = result["state"]
    _page(live, reward)
    probe.publish(result, missing_reward=False)
    live.facts.update(rewardVisible=True, rewardPending=True, paidShop=False)


def recover(live, consume_target, identity):
    """The native Closed branch would remove the item (and beacon carrier) without a pick."""
    reward = getattr(live, "_desktop_equip_offer", None)
    _bound(live, reward, identity)
    _require(consume_target is (reward.effect == BEACON) and live.facts.get("paidShop") is True
             and not live.facts.get("untracked") and not live.facts.get("rewardVisible")
             and not live.facts.get("rewardPending"))
    read_offer(live, identity)
    live.io_reward_decide()
    return live.io_reward_submit("pager reward" if reward.effect == PAGER else "equipment reward", consume_target)


def submit(live, decision, consume_target, identity):
    """Require a matching native free-pick receipt before mutating either side of the exchange."""
    from harness.core.actions import ACT
    from harness.core.execution import device_action
    from harness.screen.shop import pick_reward

    reward = getattr(live, "_desktop_equip_offer", None)
    _bound(live, reward, identity)
    kind = KINDS[reward.effect]
    page = _page(live, reward)
    slot, row, model = live.reward_slot, live.row, live.model_state
    shop = live.observed["self"]["shop"]
    cid = row.get("commandId")
    _require(consume_target is (reward.effect == BEACON)
             and decision == ("pager reward" if reward.effect == PAGER else "equipment reward")
             and type(slot) is int and slot in page and isinstance(cid, str) and cid
             and live.state.pending_action is None and "result" not in row)
    positions = [p["screenIndex"] for p in live.reader.shop_positions(live.gd.mode, shop["level"])
                 if p["engineIndex"] == slot]
    _require(len(positions) == 1 and type(positions[0]) is int)
    expected = dict(slot=slot, screenSlot=positions[0], round=reward.turn[2], id=page[slot],
                    kind=kind, fundsBefore=reward.funds, price=0, shopLevel=shop["level"])
    action = ACT["REWARD"] + slot

    def check():
        _bound(live, reward, identity, sent=True)
        command = {"name": "reward", "slot": slot}
        _require(live.row is row and live.model_state is model and type(live.reward_slot) is int and live.reward_slot == slot
                 and _matches(row, dict(commandId=cid, actionId=action, round=reward.turn[2]))
                 and type(live.action) is int and live.action == action and live.command == row["command"] == command
                 and type(live.command["slot"]) is int and type(row["command"]["slot"]) is int
                 and _page(live, reward) == page and live.observed["self"]["shop"]["level"] == expected["shopLevel"]
                 and _identity(live.offer) == (kind, expected["id"], 0, False)
                 and _matches(live.offer, dict(price=0, sold=False)))
        for state in (model, row["state"]):
            own = state["self"]
            choices = own["shop"]["rewardOffer"]["slots"]
            _require(_matches(own, dict(funds=reward.funds)) and _matches(state["match"], dict(round=reward.turn[2]))
                     and state["config"]["modeId"] == reward.turn[1]
                     and _matches(choices[slot], dict(kind=kind, id=expected["id"], price=0, sold=False)))
        if reward.coupon:
            reward.coupon.check_model(live, page)

    gain = live.chess_gain_areas(expected["id"]) if kind == "chess" else ("temp",)
    areas = ("board", "hand", "temp") if consume_target else tuple(sorted(set(gain) | {"temp"}))
    reward.sent = True
    check()
    plan = reward.coupon
    if plan:
        _pick_window(reward)
        projected = plan.prepare(live, page, expected, cid)
        chain = plan.chain
    else:
        chain = claim_page(live, reward.turn, cid, shop["level"], page, slot, equipment=True)
    with device_action(live.state, live.save, decision, areas):
        check()
        if plan:
            _pick_window(reward)
        live.state.check_prep_time(decision)
        receipt = pick_reward(live.tasker, live.reader, slot, expected_id=expected["id"],
                              expected_round=expected["round"], kind=kind)
        check()
        _require(live._joint_reward_chain is chain and _matches(receipt, dict(expected, submitted=True)))
        if plan:
            evidence = plan.accepted(live, cid, expected, projected)
        done = not plan or len(plan.picks) == plan.total
        if done:
            if not live.track.destroy(reward.item):
                _require(not plan)
                live.mark_holdings_dirty("temp")
            if consume_target:
                live.track.destroy_chess(reward.target)
                live.mark_holdings_dirty(*areas)
            elif kind == "item" or "board" in live.state.dirty_areas or not live.record_gain(action, model, expected["id"]):
                live.mark_holdings_dirty(*gain)
            live.state.pending_equipment_reward = None
            live.reader.reward_kind_hint = None
            live.note_track_gifts()
    if done:
        live._desktop_equip_offer = None
        if plan:
            live._coupon_scan = plan
    proof = dict(reward.pending, receipt=receipt, selection=expected, passiveRead=reward.read, itemId=reward.item_id,
                 targetId=reward.target_id)
    if plan:
        proof["coupon"] = evidence
    live.log({**row, "decision": decision, "result": proof})
    chain["verified"] = True
    if not done:
        reward.sent = reward.read = False
    return receipt


def recorded(row):
    """Reconcile a logged equipment pick with the model slot and the native receipt."""
    try:
        result, view = row["result"], row["state"]
        effect = ITEMS[result["itemId"]]
        kind = KINDS[effect]
        own, request = view["self"], result["selection"]
        slot = row["command"]["slot"]
        if type(slot) is not int or not 0 <= slot < 6 or row["command"]["name"] != "reward":
            return False
        chosen = own["shop"]["rewardOffer"]["slots"][slot]
        fields = dict(slot=slot, kind=kind, round=row["round"], price=0, fundsBefore=own["funds"],
                      shopLevel=own["shop"]["level"], screenSlot=request["screenSlot"], id=chosen["id"])
        return (row["decision"] == ("pager reward" if effect == PAGER else "equipment reward")
                and _positive(row["round"]) and _matches(view["match"], dict(round=row["round"]))
                and type(own["funds"]) is int and own["funds"] >= 0 and _positive(fields["shopLevel"])
                and type(fields["screenSlot"]) is int and fields["screenSlot"] >= 0
                and _positive(result["item"]) and _positive(result["target"]) and result["item"] != result["target"]
                and type(result["rackSlot"]) is int and 0 <= result["rackSlot"] < 5
                and type(result["passiveRead"]) is bool and result["effect"] == effect and result["kind"] == kind
                and isinstance(fields["id"], str) and bool(fields["id"]) and isinstance(result["targetId"], str)
                and bool(result["targetId"]) and _matches(chosen, dict(kind=kind, price=0, sold=False))
                and _matches(request, fields) and _matches(result["receipt"], dict(fields, submitted=True)))
    except (KeyError, IndexError, TypeError, AttributeError):
        return False
