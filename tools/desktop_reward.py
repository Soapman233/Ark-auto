"""Solo recruitment preferences and joint free-reward handoff checks."""
from collections import Counter
from math import isfinite
from time import perf_counter


def _joint_page(shop, *, kind="chess"):
    """Preserve engine slot numbers. Compact reward indices can move after OCR misses."""
    from harness.screen.read import shop_reward_choices
    slots = shop.get("slots")
    if (shop.get("rewardPhase") is not True or shop.get("rewardPending") is not True
            or not isinstance(slots, list) or shop.get("levelPreview")):
        return {}
    choices = shop_reward_choices(slots, min_cards=1, kind=kind, reward_phase=True)
    offers = (shop.get("rewardOffer") or {}).get("slots") or []
    if ([_identity(p) for p in offers] != [_identity(c) for _, c in choices]
            or any(c.get("sold") is not False or type(c["price"]) is not int
                   or not isinstance(c.get("id"), str) for _, c in choices)):
        return {}
    return {index: card["id"] for index, card in choices}


def _changed(prior, page, target=None):
    # An unreadable slot never proves a page transition. One new identity
    # in the previously selected slot allows planning, but can authorise
    # only that slot: the native picker rechecks the target, not its neighbours.
    old, selected = prior
    changed = {i for i in old.keys() & page.keys() if old[i] != page[i]}
    return len(changed) >= 2 or (selected in changed and target in (None, selected))


def _joint_chain(live, key):
    chain = getattr(live, "_joint_reward_chain", None)
    if chain and chain["key"] == key:
        if chain["stage"] != live.state.stage_id:
            raise RuntimeError("免费招募后地图发生变化，已停止接管")
        return chain
    return None


def claim_page(live, key, command_id, level, page, slot, *, equipment=False):
    """Keep a single history even when an equipment pick returns via Live.Yield."""
    chain = _joint_chain(live, key)
    if chain and (command_id in chain["commands"] or not chain["verified"] or level != chain["level"]
                  or any(not _changed(p, page, slot) for p in chain["pages"])):
        raise RuntimeError("免费招募未核实换页，未重复选卡")
    if not chain:
        chain = live._joint_reward_chain = dict(key=key, stage=live.state.stage_id,
                                               commands=set(), pages=[], level=level)
    if equipment:
        chain["equipment"] = True
    chain["verified"] = False
    chain["commands"].add(command_id)
    chain["pages"].append((page, slot))
    return chain


def _joint_deadline(live, ceiling=None):
    # The saved table limit alone cannot authorize an uncertain mid-round attach.
    deadline = live.prep_deadline()
    if (type(deadline) not in (int, float) or not isfinite(deadline)
            or deadline != live.state._deadline or ceiling is not None and deadline > ceiling):
        raise RuntimeError("免费招募倒计时未核实，已停止接管")
    return deadline


def submit_joint(live, key, identity):
    """Check a free operator receipt inside the device transaction, before logging it."""
    from harness.core.actions import ACT
    from harness.core.execution import device_action
    from harness.screen.shop import pick_reward

    live.guard.check()
    view, slot = live.observed, live.reward_slot
    own = view["self"]
    shop = own["shop"]
    page = _joint_page(shop)
    row, action, model = live.row, live.action, live.model_state
    command_id = row.get("commandId")
    positions = [p["screenIndex"] for p in live.reader.shop_positions(live.gd.mode, shop.get("level"))
                 if p["engineIndex"] == slot]
    if (type(slot) is not int or slot not in page or live.offer.get("id") != page[slot]
            or view["config"]["modeId"] != key[1] or view["match"]["round"] != key[2]
            or view["match"].get("stageId") not in (None, live.state.stage_id)
            or live.command != {"name":"reward", "slot":slot}
            or len(positions) != 1 or live.action != ACT["REWARD"] + slot
            or live.row.get("actionId") != live.action or live.row.get("round") != key[2]
            or live.row.get("command") != live.command or not isinstance(command_id, str) or not command_id
            or live.facts.get("rewardKind") not in (None, "chess")
            or live.facts.get("equipmentReward") or live.state.pending_equipment_reward is not None
            or type(own.get("funds")) is not int or own["funds"] < 0 or type(shop.get("level")) is not int):
        raise RuntimeError("免费招募与当前奖励页不符，未选卡")
    deadline = _joint_deadline(live)
    chain = claim_page(live, key, command_id, shop["level"], page, slot)
    expected = dict(slot=slot, screenSlot=positions[0], id=page[slot], kind="chess", round=key[2], price=0,
                    fundsBefore=own["funds"], shopLevel=shop["level"])
    # LiveRewardMixin posts the gain and decision *before* returning. Keep its
    # free-operator path here so a failed check takes device_action's original
    # recovery path, with no success log, gift processing or second input.
    decision = "recruitment reward"
    areas = live.chess_gain_areas(expected["id"])

    def bound():
        return (identity(live) == key and _joint_chain(live, key) is chain
                and live.row is row and row.get("commandId") == command_id and row.get("round") == key[2]
                and row.get("actionId") == action and row.get("command") == {"name":"reward", "slot":slot}
                and live.command == row["command"] and live.model_state is model
                and live.state.pending_equipment_reward is None and live.reward_slot == slot
                and live.offer.get("id") == expected["id"] and live.action == action)

    with device_action(live.state, live.save, decision, areas):
        # device_action checks time *before* persisting intent. Recheck at
        # dispatch, without charging mandatory picks the optional Ready reserve
        # or clearing the triggering purchase's pending timing sample.
        live.guard.check()
        if not bound():
            raise RuntimeError("免费招募保存后对局或选卡已变化，未选卡")
        _joint_deadline(live, deadline)
        live.state.check_prep_time(decision)
        receipt = pick_reward(live.tasker, live.reader, slot, expected_id=expected["id"],
                              expected_round=key[2], kind="chess")
        live.guard.check()
        if (not isinstance(receipt, dict) or receipt.get("submitted") is not True
                or any(type(receipt.get(k)) is not type(v) or receipt[k] != v for k, v in expected.items())
                or not bound()):
            raise RuntimeError("免费招募缺少同一张卡的提交回执，已停止接管")
        from desktop_shop_debit import record_reward
        record_reward(live,row,receipt)
        if "board" in live.state.dirty_areas or not live.record_gain(action, model, expected["id"]):
            live.mark_holdings_dirty(*areas)
        live.reader.reward_kind_hint = None
        live.note_track_gifts()
    live.log({**row, "decision": decision, "result": {"receipt": receipt}})
    chain["verified"] = True
    return receipt


def recheck_joint(live, key, view, seconds, previous):
    """A stale page may consume one additional passive read and no input."""
    chain = _joint_chain(live, key)
    if not chain or not chain["verified"]:
        return False
    shop = view["self"]["shop"]
    if (view["match"].get("stageId") not in (None, chain["stage"])
            or shop.get("level") != chain["level"] or shop.get("levelPreview")
            or previous is not None and (seconds is None or seconds > previous)):
        raise RuntimeError("免费招募后场面或倒计时异常，已停止接管")
    # A single priced slot can appear while free cards are still fading.
    # Do not forget the claimed page until every visible unsold offer is paid.
    slots = shop.get("slots")
    available = [p for p in slots if p is not None and p.get("sold") is not True] if isinstance(slots,list) else []
    if (shop.get("rewardPhase") is False and not shop.get("rewardPending") and not shop.get("rewardOffer")
            and available and all(p.get("sold") is False and type(p.get("price")) is int
                                  and p["price"] > 0 for p in available)):
        live._joint_reward_chain = None
        return False
    page = _joint_page(shop)
    if page and all(_changed(p, page) for p in chain["pages"]):
        return False
    deadline = _joint_deadline(live)
    live.guard.check()
    if (previous is not None or seconds is None or seconds <= 5
            or _joint_deadline(live, deadline) - perf_counter() <= 5):
        raise RuntimeError("免费招募未核实换页，未重复选卡")
    return True


def _held_ids(live, board, hand):
    """Check capacity and identities without changing the native holdings ledger."""
    from harness.core.actions import HAND, TEMP

    if (len(hand) != HAND or not any(p is None for p in hand)
            or any(live.track.temp[TEMP:]) or live.track._handslot("chess") < 0):
        return None
    cards = [p["id"] for p in hand if p and p["kind"] == "chess"]
    if live.state.dirty_areas:
        # Taking the first free reward leaves the hand dirty until the chain
        # ends. Only use a complete recognition from the exact current frame.
        observation, image = live.reader.preparation_frame
        if (set(live.state.dirty_areas) != {"hand"} or observation is not live.observed
                or image is None or any(p and p["kind"] != "chess" for p in hand)):
            return None
        from harness.screen.hand import bench_matches
        try:
            rows = bench_matches(live.reader, image, view="shopExpanded")
        except (OSError, RuntimeError):
            # Optional recognition must neither convert cancellation into a
            # switch nor require this extra model to claim a native reward.
            live.guard.check()
            return None
        if (sorted(p["screenSlot"] for p in rows) != list(range(HAND))
                or not any(p["status"] == "empty" for p in rows)
                or any(p["status"] != "empty" and (p["status"] != "occupied" or not p.get("id"))
                       for p in rows)):
            return None
        fresh = [p["id"] for p in rows if p["status"] == "occupied"]
        if Counter(cards) - Counter(fresh):
            return None
        cards = fresh
    return cards + [p["id"] for p in board if p and p["kind"] == "chess"]


def _identity(offer):
    if not offer:
        return None
    return tuple(offer.get(k) for k in ("kind", "id", "price", "sold"))


def _candidate(live):
    from harness.core.actions import ACT
    from harness.screen.read import shop_reward_choices

    state, facts, row = live.state, live.facts, live.row
    rnd = state.round
    if (live.req.get("preferReward") is not True or live.req.get("mode") != "solo" or live.a.multi
            or live.style.get("status") != "rules" or live.backend.capabilities.adapter != "alpha-ark"
            or facts.get("screen") != "preparation" or facts.get("equipmentReward") is not False
            or facts.get("rewardKind") not in (None, "chess") or facts.get("rewardEffect")
            or facts.get("paidShop") or state.pending_equipment_reward or state.pending_mimic_recruit
            or state.pending_action or state.reconnecting or state.shop_level_uncertain
            or state.layout_step or state.layout_before or state.end_round == rnd
            or type(rnd) is not int or state.prep_round != rnd
            or getattr(live, "_style_reward_round", None) == rnd
            or row.get("decision") != "reward" or row.get("decisionSource") or "result" in row
            or live.command.get("name") != "reward" or row.get("command") != live.command):
        return None
    st, obs = live.model_state, live.observed
    own, actual = st["self"], obs["self"]
    shop, screen = own["shop"], actual["shop"]
    disabled = st["match"].get("disabledBonds")
    if (rnd != row.get("round") or rnd != st["match"].get("round") or rnd != obs["match"].get("round")
            or not isinstance(disabled, list) or not state.mode_id.startswith("mode_single_")
            or st["config"].get("modeId") != state.mode_id or obs["config"].get("modeId") != state.mode_id
            or st["match"].get("stageId") != state.stage_id or obs["match"].get("stageId") != state.stage_id
            or not state.stage_id or type(actual.get("funds")) is not int
            or actual["funds"] < 0 or actual["funds"] != own.get("funds")
            or type(actual.get("deployCount")) is not int or actual["deployCount"] != own.get("deployCount")
            or actual["deployCount"] != live.track.deployed_chess_count()
            or type(screen.get("level")) is not int or screen["level"] != shop.get("level")
            or any(s.get("rewardPhase") is not True or s.get("rewardPending") is not True
                   for s in (shop, screen))):
        return None

    # Rebuild the exact native map from the pre-encoding observation. The
    # action index, screen slot and compact reward list are different notions.
    visible = screen.get("slots") or []
    if any(c is not None and c.get("sold") is not True and c.get("kind") != "chess"
           for c in visible):
        return None
    choices = shop_reward_choices(visible, min_cards=3, kind="chess", reward_phase=True)
    if len(choices) != 3 or any(c.get("sold") is not False or type(c.get("price")) is not int
                                or c["price"] != 0 for _, c in choices):
        return None
    visible_offers = (screen.get("rewardOffer") or {}).get("slots") or []
    if [_identity(p) for p in visible_offers] != [_identity(c) for _, c in choices]:
        return None
    check = {"self": {"shop": {}}}
    phase, legal, mapping = live.backend.reward_view(check, choices)
    offers = (shop.get("rewardOffer") or {}).get("slots") or []
    expected = check["self"]["shop"]["rewardOffer"]["slots"]
    index = live.command.get("slot")
    if (phase != "reward" or legal != slice(ACT["REWARD"], ACT["PERSONAL"])
            or [_identity(c) for c in offers] != [_identity(c) for c in expected]
            or type(index) is not int or index not in mapping or live.reward_slot != mapping[index]
            or live.action != ACT["REWARD"] + index or row.get("actionId") != live.action
            or _identity(live.offer) != _identity(offers[index])):
        return None

    names = live.style["core"]
    records = {i: live.gd.chess(offers[i]["id"]) for i in mapping}
    if any(not c or c.get("isGolden") or not c.get("name") for c in records.values()):
        return None
    current = records[index]
    if current["name"] in names or not any(c["name"] in names for c in records.values()):
        return None
    held = _held_ids(live, own["board"], own["hand"])
    if held is None or any(not live.gd.chess(key) for key in held):
        return None
    held_names = {live.gd.chess(key)["name"] for key in held}
    if current["name"] in held_names:
        return None  # Never displace an intended pair/upgrade.
    allowed = live.rules.pool_initial(disabled)
    eligible = [(names.index(c["name"]), i) for i, c in records.items()
                if c["name"] in names and c["name"] not in held_names
                and c["tier"] == current["tier"] and offers[i]["id"] in allowed
                and (c.get("baseId") or offers[i]["id"]) not in state.sold_bases
                and not live.track.merge_chess_sources(offers[i]["id"])]
    if not eligible:
        return None
    _, choice = min(eligible)
    return choice, mapping[choice], offers[choice], records[choice]["name"]


def apply(live):
    """Adjust only the proposal. Native io_reward_submit retains all validation and accounting."""
    from harness.core.actions import ACT

    try:
        candidate = _candidate(live)
    except (KeyError, AttributeError, IndexError, TypeError, ValueError):
        # A partial/unsupported observation must not replace the native decision.
        return False
    if candidate is None:
        return False
    index, screen_slot, offer, name = candidate
    action = ACT["REWARD"] + index
    live.guard.check()
    live.replace_command("style_reward", {"name": "reward", "slot": index},
                         action, live.policy_action_name(action))
    live.row.update(preferredName=name, preferredId=offer["id"], style=live.style["id"])
    live.reward_slot, live.offer = screen_slot, offer
    live._style_reward_round = live.state.round
    return True
