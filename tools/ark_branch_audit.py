"""Read-only checks for paired V3_1_1 four-seat simulations.

Use audit_pair(row, branch="buy") and audit_pair(row, branch="offer") separately.
For legacy, mixed buy/offer trajectories use the default branch="guided".
paired_input(row, mode, extractor, branch=...) calls the extractor only on the
first actual policy difference. Do not treat branches as independent seeds.

The trace gives counts for skipped commands, not an engine state history.
The recorded card policy excludes mergers and sells. Only exact debits and
ordinary single-card delivery are verifiable here. Fail closed on other effects.
"""
from collections import Counter
from copy import deepcopy
from json import dumps
from math import isfinite

STANDARD = "mode_multi_funny"
ABYSS = "mode_multi_abyss"
# V3_1_1 mode rules. Derive the phase from the round, not the recorded boss flag.
_PREP = (0, 65, 65, 65, 95, 95, 100, 105, 105, 125, 125, 125, 125, 150, 195, 215)
_BOSS = 14
_OBSERVE = 11.823
_COST = {"buy": 12.1, "offer": 27}


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _count(n):
    _require(type(n) is int and n >= 0, "invalid count")
    return n


def _same(a, b):
    # JSON equality also distinguishes true from 1, unlike ordinary Python equality.
    return dumps(a, sort_keys=True, allow_nan=False) == dumps(b, sort_keys=True, allow_nan=False)


def _card(shop, action):
    kind = action["kind"]
    if kind not in _COST:
        _require(kind in ("level", "refresh", "end"), "unsupported action")
        return None
    slots = (shop["rewardOffer"] if kind == "offer" else shop)["slots"]
    idx = _count(action["idx"])
    _require(idx < len(slots), "invalid slot")
    slot = slots[idx]
    _require(slot and slot["kind"] == "chess" and slot["sold"] is False and slot["id"], "invalid card")
    _count(slot["price"])
    return slot


def _receipt(event, me, action):
    tx = event["receipt"]
    kind, shop = action["kind"], me["shop"]
    _require(_count(tx["round"]) == event["round"] and _count(tx["decision"]) == event["decision"]
             and _same(action, event["selected"]) and _same(action, tx["action"]), "receipt binding")
    if kind == "end":
        _require(tx["source"] == "end" and tx["ok"] is None, "end is not a trade")
    else:
        _require(tx["source"] == "C.apply" and tx["ok"] is True, "failed or unconfirmed action")

    sold = [s["sold"] if s is not None else None for s in shop["slots"]]
    before, after = me["hand"], tx["handAfter"]
    _require(len(before) == len(after), "hand size changed")
    gained = []
    for old, new in zip(before, after, strict=True):
        if old is not None:
            _require(new and all(new[k] == old[k] for k in ("kind", "uid", "id")), "lost hand item")
        elif new is not None:
            gained.append(new)

    card = _card(shop, action)
    if card is not None:
        slot = tx["slot"]
        cost = card["price"]
        _require(slot and slot["id"] == card["id"] and slot["kind"] == card["kind"]
                 and _count(slot["price"]) == cost and slot["soldBefore"] is False
                 and slot["soldAfter"] is True, "unconfirmed card sale")
        owned = {p["uid"] for area in ("hand", "temp", "board") for p in me[area] if p}
        _require(len(gained) == 1 and gained[0]["id"] == card["id"] and gained[0]["kind"] == "chess"
                 and _count(gained[0]["uid"]) not in owned, "missing distinct card delivery")
        if kind == "buy":
            sold[action["idx"]] = True
    else:
        _require(tx["slot"] is None and not gained, "unexpected transfer")
        if kind == "refresh":
            cost = _count(shop["refreshPrice"])
            sold = [False] * len(sold)
        else:
            cost = 0 if kind == "end" else _count(shop["upgradePrice"])
    _require(_same(tx["shopSoldAfter"], sold), "shop state after action")
    _require(_count(tx["fundsBefore"]) == _count(me["funds"]) and type(tx["delta"]) is int
             and _count(tx["fundsAfter"]) - tx["fundsBefore"] == tx["delta"] == -cost, "debit mismatch")
    _count(tx["offersAfter"])


def _event(e, opening, config, branch, control, prior_lp):
    state, left = e["fixture"]["state"], e["fixture"]["left"]
    r, kind = e["round"], e["proposal"]
    me, match = state["self"], state["match"]
    shop = me["shop"]
    _require(all(state["config"][k] == v for k, v in config.items()) and _count(match["round"]) == r
             and match["stageId"] == opening["stage"] and match["bossId"] == opening["boss"]
             and set(match["drawnDisabledBonds"]) == set(opening["disabled"])
             and set(match["disabledBonds"]) == set(opening["disabled"]) | set(opening["staticOff"])
             and me["bandId"] == opening["bands"][0] and me["playerId"] == "ai_0"
             and e["fixture"]["priorLp"] == prior_lp, "different match, seat, or previous life")
    boss = r >= _BOSS
    _require(e["boss"] is boss and type(left) in (int, float) and isfinite(left)
             and 0 <= left <= _PREP[r] - _OBSERVE + 1e-9, "boss or preparation time")
    old = e["original"]
    _require(kind in _COST and kind == e["action"]["kind"] and old != e["action"]
             and (kind == "offer") == (old["kind"] == "offer") == (shop["rewardOffer"] is not None)
             and shop["rewardPhase"] is (kind == "offer"), "invalid proposal or phase")
    new_card, old_card = _card(shop, e["action"]), _card(shop, old)
    price = new_card["price"]
    original_price = old_card["price"] if old_card else None
    _require(price <= me["funds"] and (original_price is None or original_price <= me["funds"]),
             "unaffordable alternative")
    if branch != "guided":
        _require(_same(e["price"], price) and _same(e["originalPrice"], original_price), "proposal price")
    seconds = (26 if boss else 12) + _COST[kind]
    eligible = left >= seconds
    _require(e["required"] == seconds and e["eligible"] is eligible, "invalid decision budget")
    reasons = []
    if not eligible:
        reasons = ["insufficient_time"]
    elif control:
        reasons = ["control"]
    elif branch != "guided":
        if branch != kind:
            reasons = ["other_arm"]
        elif not (price > 0 if kind == "buy" else price == original_price == 0):
            reasons = ["outside_price_scope"]
    take = not reasons
    _require(e["adopted"] is take and e["reasons"] == reasons, "branch policy mismatch")
    _receipt(e, me, e["action"] if take else old)


def _settlement(a, config):
    rounds = a["rounds"]
    last, n = rounds[-1], len(rounds)
    _require(all(type(a[k]) is bool for k in ("alive", "win", "formed", "ever")), "result flags")
    hidden, reached = a["hidden"], a.get("hiddenReached")
    if config["hiddenRound"] is None:
        _require(hidden is None and reached is None, "standard has no hidden round")
    else:
        _require(type(hidden) is bool and type(reached) is bool and (not hidden or reached)
                 and (not reached or a["win"]), "hidden result")
    passed = _count(a["passed"])
    _require(passed == _BOSS + int(bool(hidden)) if a["win"] else passed < _BOSS, "team result")
    final = _BOSS + int(bool(reached)) if a["win"] else passed + 1
    # A seat may be eliminated before teammates win. Team HP can be zero at
    # final assault while the seat is still marked alive by the engine.
    _require(n <= final and (not a["alive"] or n == final)
             and _count(a["seatRounds"]) == (passed if a["alive"] else n - 1)
             and (_count(a["life"]) == 0 or a["alive"]), "seat result")
    _require(a["formed"] is last["formed"] and a["ever"] is any(t["formed"] for t in rounds)
             and a["cores"] == last["cores"] and a["target"] == last["layers"]
             and a["peak"] == max(t["layers"] for t in rounds), "formation result")
    for key in ("lpLost", "leaks"):
        series = [_count(t[key]) for t in rounds] + [_count(a[key])]
        _require(series == sorted(series), "decreasing " + key)


def _arm(a, opening, config, branch, control):
    rounds, events = a["rounds"], a["events"]
    _require(0 < len(rounds) <= (config["hiddenRound"] or _BOSS), "round range")
    _settlement(a, config)
    skips = Counter()
    pos = offset = cutoffs = late = 0
    for r, row in enumerate(rounds, 1):
        selection = row["selection"]
        _require(_count(row["round"]) == r and type(row["formed"]) is bool, "round order")
        n = _count(selection["choices"])
        skipped = {k: _count(v) for k, v in selection["skip"].items()}
        skips.update(skipped)
        cutoffs += _count(selection["cutoffs"])
        closed, prev, left, start = False, offset, float("inf"), pos
        while pos < len(events) and events[pos]["round"] == r:
            e = events[pos]
            _require(_count(e["round"]) == r and not closed and prev < _count(e["decision"]) <= offset + n,
                     "out-of-order or reused round")
            _event(e, opening, config, branch, control, rounds[r-2]["lp"] if r > 1 else None)
            _require(e["fixture"]["left"] < left, "countdown reversed")
            prev, left, closed = e["decision"], e["fixture"]["left"], e["eligible"]
            late += int(not closed)
            pos += 1
        _require(selection["eligible"] is closed and sum(skipped.values()) + pos - start == n,
                 "decision coverage")
        offset += n
    _require(pos == len(events) and offset == _count(a["decisions"]) and cutoffs == _count(a["cutoffs"])
             and _same(dict(skips), a["skipCounts"]) and _count(a["stale"]) == 0
             and late == _count(a["lateAttempts"]), "trajectory totals")


def _without_reason(event):
    return {k: v for k, v in event.items() if k != "reasons"}


def _check(pair, mode, branch):
    branch = "buy" if branch == "paid" else branch
    mode = mode if mode is not None else pair["mode"]
    _require(branch in ("guided", "buy", "offer") and mode in (STANDARD, ABYSS), "unsupported branch or mode")
    opening = pair["opening"]
    _require(pair["version"] == "act3autochess@V3_1_1" and mode == pair["mode"] == opening["modeId"]
             and len(opening["bands"]) == 4 and pair["band"] == opening["bands"][0] == "band_bonus",
             "opening mismatch")
    config = dict(modeId=mode, difficulty="FUNNY" if mode == STANDARD else "ABYSS",
                  bossRound=_BOSS, lastRound=_BOSS, hiddenRound=None if mode == STANDARD else _BOSS + 1)
    base = pair["base"]
    guided = pair["guided"] if branch == "guided" else pair["guided"][branch]
    _require(pair["replayOk"] is True and _same(base, pair["replay"]), "baseline replay mismatch")
    _arm(base, opening, config, branch, True)
    _arm(guided, opening, config, branch, False)
    a, b = base["events"], guided["events"]
    first = next((i for i, e in enumerate(b) if e["adopted"]), None)
    stop = len(b) if first is None else first
    _require(len(a) >= stop and all(_same(_without_reason(x), _without_reason(y))
             for x, y in zip(a[:stop], b[:stop], strict=True)), "divergent earlier events")
    if first is None:
        _require(len(a) == len(b) and _same(dict(base, events=[]), dict(guided, events=[])),
                 "no-op branch changed trajectory")
        return None
    _require(first < len(a), "missing baseline event")
    r = b[first]["round"]
    def pre(e):
        return {k:v for k,v in e.items() if k not in ("reasons","adopted","selected","receipt")}
    _require(_same(base["rounds"][:r-1], guided["rounds"][:r-1])
             and _same(pre(a[first]), pre(b[first])), "divergent switch prefix")
    return a[first]


def _validated(pair, mode, branch):
    try:
        return _check(pair, mode, branch)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError("incomplete or invalid branch trace") from exc


def audit_pair(pair, mode=None, *, branch="guided"):
    """Reject malformed traces and report the shared switch point, if any."""
    first = _validated(pair, mode, branch)
    return dict(eligible=first is not None, decision=first["decision"] if first else None,
                round=first["round"] if first else None)


def _view(state):
    """Project the recorded fields read by both 062 extractors, never arbitrary fixture extensions."""
    def take(obj, keys):
        return {k:obj[k] for k in keys.split() if k in obj}

    def slots(surface):
        return [take(s, "kind id sold price frozen") if s else None for s in surface["slots"]]

    me = state["self"]
    own = take(me, "bandId playerId lp funds deployCount deployCap")
    own["bonds"] = [take(b, "bondId count tier layers active") for b in me["bonds"]]
    for area in ("hand", "board", "temp"):
        own[area] = [take(p, "uid id kind") if p else None for p in me[area]]
    shop = me["shop"]
    offer = shop["rewardOffer"]
    own["shop"] = take(shop, "level maxLevel refreshPrice upgradePrice freeRefreshes frozen rewardPhase")
    own["shop"].update(slots=slots(shop), rewardOffer=None if offer is None else dict(slots=slots(offer)))
    return dict(config=take(state["config"], "modeId difficulty lastRound bossRound hiddenRound"),
                match=take(state["match"], "round stageId bossId disabledBonds drawnDisabledBonds spRound"), self=own)


def paired_input(pair, mode, features, *, branch="guided"):
    """Project pre-action inputs only. No decision number, receipts, scores, seeds or subsequent state."""
    e = _validated(pair, mode, branch)
    if e is None:
        return None
    data = {k:e[k] for k in ("round","proposal","name","boss")}
    for side in ("action","original"):
        data[side] = {k:v for k,v in e[side].items() if k in ("kind","idx")}
    fixture = e["fixture"]
    data["fixture"] = dict(state=_view(fixture["state"]), left=fixture["left"], priorLp=fixture["priorLp"])
    values = features(pair["style"], deepcopy(data))
    _require(isinstance(values, dict) and values and all(isinstance(k, str)
             and type(v) in (int,float) and isfinite(v) for k,v in values.items()), "invalid features")
    return values
