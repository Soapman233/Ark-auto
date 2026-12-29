"""Use a legal hand placement from the same inference when a proposal cannot fit."""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from functools import lru_cache
import json
from math import ceil, isfinite
from time import perf_counter
from types import SimpleNamespace

from desktop_resolution import JointClock, ensure_clear

_live = ContextVar("fill_before_removal", default=None)


def observe(live, row):
    """Keep only the immediately preceding completed, guarded board sale."""
    if getattr(live, "_field_sale", None) is not None:
        live._field_sale = None
    if not isinstance(getattr(live, "clock", None), JointClock):
        return
    try:
        if (row["decision"] != "prep" or row["command"]["name"] != "sell"
                or not row["replacementWindow"]["fundedPurchase"]
                or row["removalClock"]["node"] != "Board.ClickSell"
                or row["result"].get("submitted", True) is not True):
            return
        s = live.state
        live._field_sale = (s, s.game, s.round, s.actions, live.backend, live.sc,
                            frozenset(live.backend.benched), deepcopy(row))
    except (KeyError, TypeError, AttributeError):
        return


def _previous_sale(live):
    saved = getattr(live, "_field_sale", None)
    if saved is None:
        return None
    live._field_sale = None
    state, game, rnd, steps, backend, sc, bench, row = saved
    if (state is live.state and (game, rnd, steps) == (state.game, state.round, state.actions)
            and backend is live.backend and sc is live.sc and bench == backend.benched):
        return row
    return None


def undo_count(backend, command, row, before):
    """Refund exactly one speculative increment when the clock issued Ready."""
    key = {"buy":"buys", "sell":"sells", "refresh":"refreshes"}.get(command.get("name"))
    if key is None or before is None or not isinstance(getattr(backend, "counts", None), dict):
        return
    old = before.get(key, 0)
    expected = {"kind":command["name"]}
    if key == "buys":
        expected["idx"] = command.get("slot")
    elif key == "sells":
        expected["uid"] = command.get("uid")
    if (type(old) is int and type(backend.counts.get(key)) is int and backend.counts[key] == old + 1
            and (row.get("alphaArk") or {}).get("action") == expected):
        backend.counts[key] = old


def _resolved(live):
    card = getattr(live, "_unconfirmed_card", None)
    if card is None:
        return True
    s = live.state
    # Retain the original evidence, but do not give last round's offer
    # authority over a freshly inventoried, later round in this same game.
    return (isinstance(card, tuple) and len(card) == 6 and type(card[0]) is int
            and card[0] == s.game and type(card[1]) is int and 0 < card[1] < s.round
            and type(card[2]) is int and card[2] > 0 and type(card[3]) is int and card[3] >= 0
            and isinstance(card[4], str) and card[4] and type(card[5]) is int and card[5] > 0
            and s.holdings_round == s.prep_round == s.round and live.facts.get("holdingsApplied") is True)


@contextmanager
def decision(live):
    token = _live.set(live)
    try:
        yield
    finally:
        _live.reset(token)


def _passive(live, view):
    """Only the verified score-only attachment can coexist with a base purchase fallback."""
    model, req = live.squad10, live.req
    if model is None:
        return not req.get("alliance13")
    from desktop_alliance import Preview, MODE, BAND
    s = live.state
    return (type(model) is Preview and req.get("alliance13") is True
            and req.get("squad10", False) is False and model.game == s.game
            and model.key == (MODE, BAND, s.stage_id) == (s.mode_id, s.band_id, s.stage_id)
            and req.get("style") == model.style["id"] == live.style["id"]
            and model.latest == (s.game, s.round, view["self"]["lp"]))


def _current(live, view):
    from desktop_recovery import _eligible
    s, own, hud = live.state, view["self"], live.observed["self"]
    actual = live.track.to_screen(include_overflow=True)["self"]
    return (_eligible(live) and live.clock.pc is live.guard.pc
            and _passive(live, view) and not live.req.get("finishLayoutOnly")
            and live.reverse is None
            and live.model_state == view and s.round == s.clock_round == view["match"]["round"]
            and s.stage_id == view["match"]["stageId"] and view["config"]["modeId"] == s.mode_id
            and s.mode_id == live.reader.mode_id_hint == live.gd.mode_id
            and s.band_id == own["bandId"] and live.backend.turn == (s.game, s.round)
            and live.prep_deadline() is not None and not (s.dirty_areas or s.move_history
              or s.layout_step or s.layout_before or s.end_round is not None or s.dirty_rack_slot is not None)
            and _resolved(live)
            and not any(getattr(live, name, None) for name in ("facing_pending", "core_conflicts",
                        "_shop_rescan", "_shop_refresh", "_shop_field_scan"))
            and getattr(live, "_ready_attempt", None) != (s.game, s.round)
            and not (getattr(live, "stop_event", None) and live.stop_event.is_set())
            and not any(live.facts.get(k) for k in ("mimic", "levelPreview", "ending", "upgradePending"))
            and all(seat["canReady"] is True and type(seat["deployCount"]) is int
                    and type(seat["deployCap"]) is int and seat["deployCount"] == own["deployCount"]
                    and seat["deployCap"] == own["deployCap"]
                    and not any(seat["shop"].get(k) for k in ("rewardPhase","rewardPending","rewardOffer","levelPreview"))
                    for seat in (own,hud))
            and own["deployCount"] == live.track.deployed_chess_count()
            and all(own[k] == actual[k] for k in ("board","hand","temp")))


def prepare(sc, view, options):
    live = _live.get()
    if live is None:
        return None
    _live.set(None)
    try:
        previous = _previous_sale(live)
        own, s, backend = view["self"], live.state, live.backend
        if (not isinstance(live.clock, JointClock) or not live.a.multi or live.sc is not sc
                or live.req.get("finishLayoutOnly")
                or s.round in (live.gd.boss_round, live.gd.hidden_round) or own["deployField"] != "normal"
                or not 0 < own["deployCount"] < own["deployCap"] <= 12 or len(own["hand"]) != 10
                or not any(p and p.get("kind") == "chess" for p in own["hand"])
                or options.get("stats") != dict(backend.counts, steps=s.actions)
                or options.get("fielded") != sorted(backend.fielded)
                or options.get("benched") != sorted(backend.benched)
                or options.get("frozen") is not bool(s.freezes) or not _current(live,view)):
            return None
    except (KeyError, TypeError, AttributeError, ValueError):
        return None
    ensure_clear(live)
    live.guard.check()
    return SimpleNamespace(live=live, view=deepcopy(view), deadline=live.prep_deadline(), previous=previous,
                           preview=live.squad10,
                           seq=sc.seq+1, sc=sc, turn=backend.turn, counts=backend.counts.copy(),
                           benched=set(backend.benched), fielded=set(backend.fielded))


def _ranking(rows, action, probability, total, detail, own=None):
    if not isinstance(rows, list) or not rows or len(rows) != detail["fields"]:
        return False
    prev = slot = -1
    seen = set()
    if own is not None and "original" in detail:
        # The base enumerator emits END, shop actions and chess sales before
        # the contiguous field segment. Withdrawals follow that segment.
        first, last = rows[0]["i"], rows[-1]["i"]
        count = sum(1 for p in own["hand"] if p and p.get("kind") == "chess")
        original, idx = detail["original"], detail["originalIndex"]
        if (type(idx) is not int or not 0 < idx < total or first < 1 + count + own["deployCount"]
                or (idx <= last if original["kind"] == "bench" else idx >= first)):
            return False
    for row in rows:
        i, p, act = row["i"], row["p"], row["act"]
        if (type(i) is not int or not prev < i < total or i == detail["originalIndex"]
                or type(p) not in (float,int) or not 0 <= p <= detail["originalProbability"]
                or act["kind"] != "field" or type(act["uid"]) is not int or act["uid"] in seen):
            return False
        if own is not None:
            to = act.get("to") or {}
            hand = [j for j,piece in enumerate(own["hand"]) if piece and piece.get("kind") == "chess"
                    and piece.get("uid") == act["uid"]]
            if (set(act) != {"kind","uid","to"} or len(hand) != 1 or hand[0] <= slot
                    or act["uid"] <= 0 or prev >= 0 and i != prev+1
                    or any(q and q.get("uid") == act["uid"] for q in own["board"]+own["temp"])
                    or type(to.get("row")) is not int or type(to.get("col")) is not int
                    or set(to) != {"area","row","col"} or to["area"] != "board"
                    or f'{to["row"]},{to["col"]}' not in own["deployTiles"]
                    or any(q and (q["row"],q["col"]) == (to["row"],to["col"]) for q in own["board"])):
                return False
            slot = hand[0]
        prev = i
        seen.add(act["uid"])
    selected = max(rows, key=lambda r:r["p"])
    mass = sum(row["p"] for row in rows)
    top = detail["originalProbability"]
    return ((own is None or mass + (total-len(rows))*top >= 1-1e-9)
            and mass + top <= 1.000000001
            and selected == dict(i=detail["selectedIndex"], act=action, p=probability))


def _offer(own, slot):
    cards, funds = own["shop"]["slots"], own["funds"]
    if type(slot) is not int or not 0 <= slot < len(cards) or type(funds) is not int:
        return None
    card = cards[slot]
    if (card and card.get("sold") is False and card.get("kind") == "chess"
            and isinstance(card.get("id"),str) and card["id"] and type(card.get("price")) is int
            and 0 < card["price"] <= funds):
        return card["id"], card["price"], funds


def _original(own, original):
    kind = original["kind"]
    if kind == "buy":
        return set(original)=={"kind","idx"} and _offer(own, original["idx"]) is not None
    uid = original["uid"]
    if (type(uid) is not int or uid <= 0
            or sum(bool(p and p["uid"] == uid and p["kind"] == "chess") for p in own["board"]) != 1
            or any(p and p["uid"] == uid for p in own["hand"] + own["temp"])):
        return False
    if kind == "sell":
        return original == dict(kind="sell", uid=uid)
    free = next((i for i,p in enumerate(own["hand"]) if p is None),None)
    return (free is not None and type((original.get("to") or {}).get("idx")) is int
            and original == dict(kind="bench", uid=uid, to=dict(area="hand", idx=free)))


@lru_cache(maxsize=1)
def _catalog():
    from desktop_move_audit import _KIT
    return json.loads((_KIT/"data/catalog-newsim.json").read_bytes())["raw"]


def _targets(view, rows):
    """Independently check every field against this stage's ordered, calibrated cells."""
    from desktop_move_audit import _points
    stage, own = view["match"]["stageId"], view["self"]
    raw = _catalog()
    pts = _points(stage, "normal")
    valid = pts["normal"].keys() & pts["drag"].keys()
    layout = raw["stages"][stage]["deployTiles"]["normal"]
    tiles = {f"{r},{c}":kind for source,kind in (("melee","melee"),("rangedOnly","ranged"))
             for r,c in layout[source] if (r,c) in valid}
    if list(tiles.items()) != list(own["deployTiles"].items()):
        return False
    occupied = {f'{p["row"]},{p["col"]}' for p in own["board"] if p}
    hand = {p["uid"]:p["id"] for p in own["hand"] if p}
    for row in rows:
        act = row["act"]
        record = raw["chess"][hand[act["uid"]]]
        high = record.get("rangedTilesOnly") is True
        melee = (record.get("position") or "").upper()=="MELEE" and not record.get("placeOnRanged") and not high
        first = next((k for k,t in tiles.items() if k not in occupied
                      and not (high and t=="melee" or melee and t=="ranged")),None)
        if first != f'{act["to"]["row"]},{act["to"]["col"]}':
            return False
    return True


def _window_ok(own, original, window, device, strict):
    if window["source"] != original["kind"]:
        return False
    if original["kind"] == "buy":
        from desktop_clock import _COLD
        category = window["category"]
        return (category in ("buy","buy+merge","buy+bonus") and type(window["slot"]) is int
                and window["slot"] == original["idx"] and type(window["price"]) is int
                and _offer(own,window["slot"]) == (window["id"],window["price"],own["funds"])
                and window["reserveSec"] >= round(12+_COLD[category],1))
    if (original["kind"] not in ("bench","sell") or window["spare"] is not True
            or type(original["uid"]) is not int or original["uid"] != window["uid"]
            or not any(p and p["kind"]=="chess" and p["uid"]==original["uid"] for p in own["board"])):
        return False
    if not strict:
        return True
    leg = 5.2 if device=="pc" else 4.5
    first = leg if original["kind"]=="bench" else (7.6 if device=="pc" else 6.2)
    return (window["readySec"]==12 and window["hudSec"]==1 and window["buySec"]==0
            and window["moveSec"] >= leg and window["firstSec"] >= first
            and window["afterSec"] == round(13+window["moveSec"],1)
            and window["reserveSec"] == round(window["firstSec"]+window["afterSec"],1))


def _quote_matches(row, detail):
    quoted, final = detail["moveSec"], row["reserveSec"]
    if type(final) not in (float, int) or not isfinite(final):
        return False
    if quoted == final:
        return True
    # A pending move can gain one or more tenths between preview and
    # dispatch. Recompute the measured interval from the same prior move.
    prior = detail.get("priorMoveLeftSec")
    preview, issued = detail["leftSec"], row["timeLeftSec"]
    if (type(prior) not in (int,float) or not isfinite(prior)
            or not prior > preview >= issued - .0051 or not quoted < final <= 42):
        return False
    def quote(left):
        return 12 + ceil(min(30, prior-left)*10 - 1e-9)/10
    return (quote(preview+.000051) <= quoted and quote(issued+.00501) <= final <= quote(issued-.00501)
            and round(final,1) == final and final-quoted <= preview-issued+.1051)


def _complete(own, index, benched):
    hand = [p["uid"] for p in own["hand"] if p and p["kind"]=="chess"]
    return (isinstance(benched, list) and sorted(set(benched)) == benched
            and all(type(v) is int and v > 0 for v in benched) and set(benched) <= set(hand)
            and [r["act"]["uid"] for r in index] == [v for v in hand if v not in benched])


def _sale_link(prev, view, window, index, benched, *, catalog):
    """Require an actual removal and the next fund observation, not the estimated credit alone."""
    try:
        if not prev or window.get("category") != "buy":
            return None
        old, own = prev["state"]["self"], view["self"]
        rnd, stage = view["match"]["round"], view["match"]["stageId"]
        sale, gate, paid = prev["replacementWindow"], prev["removalClock"], prev["result"]
        quote, uid, cap = sale["fundedPurchase"], sale["uid"], old["deployCap"]
        slot, cid, price = window["slot"], window["id"], window["price"]
        sold, = [p for p in old["board"] if p["uid"] == uid]
        if (prev["decision"] != "prep" or not isinstance(prev["commandId"], str) or not prev["commandId"]
                or prev.get("error") or paid.get("alreadyTracked") or paid.get("action","sell") != "sell"
                or prev["command"] != dict(name="sell", uid=uid)
                or prev["alphaArk"]["action"] != dict(kind="sell", uid=uid)
                or prev["alphaArk"]["ok"] is not True or prev.get("decisionSource")
                or prev["state"]["config"]["modeId"] != view["config"]["modeId"]
                or old["bandId"] != own["bandId"] or old["deployField"] != "normal"
                or prev["state"]["match"]["stageId"] != stage or paid["stageId"] != stage
                or gate["node"] != "Board.ClickSell" or gate["afterSec"] != sale["afterSec"]
                or not all(type(n) is int and n > 0 for n in (uid, cap, rnd, gate["actionId"], paid["price"]))
                or not all(type(n) is int and n == rnd for n in (prev["round"], gate["round"],
                       prev["state"]["match"]["round"], paid["before"]["round"], paid["after"]["round"]))
                or sale["source"] != "sell" or sale["spare"] is not True or sale["readySec"] != 12
                or sale["buySec"] != round(window["reserveSec"]-12,1)
                or sale["afterSec"] != round(13+sale["moveSec"]+sale["buySec"],1)
                or not 1 < cap <= 12 or not cap == old["deployCount"] == sale["count"] == sale["cap"] == own["deployCap"]
                or own["deployCount"] != cap-1 or old["canReady"] is not True or own["canReady"] is not True):
            return None
        if (paid["name"] != catalog["chess"][sold["id"]]["name"]
                or sold["kind"] != "chess" or sold.get("items") or paid.get("submitted", True) is not True
                or (sold["row"],sold["col"]) != (paid["row"],paid["col"])
                or [p for p in old["board"] if p["uid"] != uid] != own["board"]
                or any(old[k] != own[k] for k in ("hand","temp"))
                or sum(p["kind"]=="chess" for p in own["board"]) != cap-1
                or any(p and p["uid"] == uid for p in own["hand"] + own["temp"])
                or not all(type(n) is int for n in (old["funds"],paid["before"]["funds"],paid["after"]["funds"]))
                or not 0 <= old["funds"] < price or _offer(own,slot) != (cid,price,own["funds"])
                or paid["before"]["funds"] != old["funds"] or paid["after"]["funds"] != own["funds"]
                or own["funds"] != old["funds"] + paid["price"]
                or old["shop"]["level"] != own["shop"]["level"]
                or old["shop"]["slots"][slot] != own["shop"]["slots"][slot]
                or quote != dict(slot=slot,id=cid,price=price,funds=old["funds"],credit=paid["price"],
                                 reserveSec=window["reserveSec"])):
            return None
        if not _complete(own,index,benched):
            return None
        return dict(commandId=prev["commandId"],uid=uid,actionId=gate["actionId"],benched=benched)
    except (TypeError, ValueError, KeyError, AttributeError, IndexError):
        return None


def _chain_limit(buy, move):
    # Buy and deployment each include the same 12s ready floor. After the buy
    # the rack is open, so include the existing close-to-press allowance.
    return round(buy - 12 + move + 2.2, 1)


def _preview_record(record, original, rnd, view):
    from desktop_alliance import BAND, HASH, IDS, MODE
    return (isinstance(record, dict) and record.get("plan") == "alliance-13"
            and view["config"]["modeId"] == MODE and view["self"]["bandId"] == BAND
            and record.get("sha256") == HASH and record.get("style") in IDS
            and type(record.get("score")) in (float, int) and isfinite(record["score"])
            and record.get("accepted") is False and record.get("original") == original
            and type(record.get("round")) is int and record["round"] == rnd and record.get("phase") == "econ"
            and original.get("kind") == "buy")


def valid_record(row, device, *, strict=True, previous=None):
    """Reconcile one fallback against the recorded hand, target and budget."""
    from desktop_shop_field import field_candidate
    try:
        result, own = row["alphaArk"], row["state"]["self"]
        key, = {"fillBeforeRemoval","fillBeforeBuy"}.intersection(result)
        detail, action = result[key], result["action"]
        original, window = detail["original"], detail["window"]
        uid, pos = action["uid"], action["to"]
        issued = row["command"]
        if issued == {"name":"ready"} and row.get("decisionSource") == "clock":
            issued = row["proposedCommand"]
        seconds, move = detail["leftSec"], detail["moveSec"]
        if (key=="fillBeforeBuy") != (original["kind"]=="buy"):
            return False
        if "alliance13" in result and ("afterSale" in detail or not _preview_record(
                result["alliance13"], original, row["round"], row["state"])):
            return False
        if strict and (device not in ("pc","adb") or not _original(own, original)
                       or own.get("canReady") is not True or own["deployCount"] <= 0
                       or any(own["shop"].get(k) for k in ("rewardPhase","rewardPending","rewardOffer","levelPreview"))
                       or not _quote_matches(row, detail)
                       or any(k in result for k in ("candidateGuard","openingGuard","squad10","shopField","fieldBackup"))
                       or not _targets(row["state"], detail["index"])):
            return False
        limit = window["reserveSec"]
        if "afterSale" in detail:
            sale = detail["afterSale"]
            if (not strict or key != "fillBeforeBuy" or not sale or sale["commandId"] == row["commandId"]
                    or sale != _sale_link(previous,row["state"],window,detail["index"],sale["benched"],catalog=_catalog())):
                return False
            limit = _chain_limit(limit, move)
        alt = dict(detail, action=action, probability=result["probability"])
        field_candidate(SimpleNamespace(benched=set(),fielded=set()),own,
                        dict(result,probability=detail["originalProbability"]),alt)
        return (row["decision"] == "prep" and row["round"] == row["state"]["match"]["round"]
                and result["ok"] is True and row.get("commandId") and own["deployField"] == "normal"
                and type(seconds) in (int,float) and isfinite(seconds)
                and type(move) in (int,float) and move >= (17.2 if device=="pc" else 16.5)
                and type(detail.get("bufferSec",1)) in (int,float) and detail.get("bufferSec",1) in (1,2.2)
                and move + detail.get("bufferSec",1) <= seconds <= limit
                and 0 < row["timeLeftSec"] <= seconds+.006
                and window["count"] == own["deployCount"] < own["deployCap"] == window["cap"]
                and _window_ok(own, original, window, device, strict)
                and sum(bool(p and p["kind"] == "chess" and p["uid"] == uid) for p in own["hand"]) == 1
                and not any(p and (p["row"],p["col"]) == (pos["row"],pos["col"]) for p in own["board"])
                and issued == dict(name="move",uid=uid,to=pos,dir="RIGHT")
                and _ranking(detail["index"],action,result["probability"],result["count"],detail,
                             own if strict else None))
    except (KeyError, TypeError, AttributeError, RuntimeError, ValueError, OverflowError, OSError, IndexError):
        return False


def choose(plan, view, result):
    from harness.adapters.alpha import decode
    from desktop_shop_field import field_candidate, field_source
    alt = result.pop("fieldBackup")
    if not plan or not isinstance(alt, dict):
        raise RuntimeError("备选补位缺少整备记录")
    live = plan.live
    live.guard.check()
    ensure_clear(live)
    backend, original = live.backend, result["action"]
    if (live.sc is not plan.sc or plan.seq != plan.sc.seq or result.get("id") != plan.seq
            or result.get("ok") is not True or plan.view != view or not _current(live,view)
            or plan.turn != backend.turn or plan.counts != backend.counts
            or backend.fielded != plan.fielded or backend.benched != plan.benched
            or not _original(view["self"], original) or live.squad10 is not getattr(plan, "preview", None)
            or any(k in result for k in ("squad10","openingGuard","candidateGuard","shopField"))):
        raise RuntimeError("补位候选与原始决策不符")
    if live.squad10 is not None:
        # No new authority for sales, withdrawals, or a chain following a sale.
        # A preview can have no further proposal after it has scored once.
        if original["kind"] != "buy" or getattr(plan, "previous", None):
            return result
        if "alliance13" in result and not _preview_record(result["alliance13"], original, live.state.round, view):
            raise RuntimeError("试评记录与原始购买不符")
    deadline, _ = live._joint_ready_bounds()
    if deadline != plan.deadline:
        raise RuntimeError("补位时限已变化")
    own = view["self"]
    seconds = deadline - perf_counter()
    def preview(action):
        _, cmd = decode(action, own)
        clock = deepcopy(live.clock)
        limit = clock.reserve(cmd, seconds, rnd=live.state.round, boss=False, view=view, track=live.track,
                              unavailable=plan.benched | plan.fielded)
        if action["kind"] == "buy":
            slot = action["idx"]
            offer = _offer(own,slot)
            if (not offer or offer != _offer(live.observed["self"],slot) or not clock._pending
                    or own["shop"]["level"] != live.state.shop_level
                    or live.observed["self"]["shop"]["level"] != live.state.shop_level):
                return limit, None
            return limit, dict(source="buy",slot=slot,count=own["deployCount"],cap=own["deployCap"],
                               reserveSec=limit,category=clock._pending[1],price=offer[1],id=offer[0])
        return limit, clock.last_replacement
    limit, window = preview(original)
    if not window or window.get("spare") is False:
        return result
    sale = None
    previous = getattr(plan, "previous", None)
    if previous and original["kind"] == "buy" and window["category"] == "buy":
        if not _complete(own, alt.get("index") or [], sorted(plan.benched)):
            return result
    if seconds > limit:
        if (not previous or original["kind"] != "buy" or window["category"] != "buy"
                or live.state.pending_action is not None or live.observed["self"]["funds"] != own["funds"]):
            return result
        sale = _sale_link(previous, view, window, alt.get("index"), sorted(plan.benched),catalog=live.gd.raw)
        if not sale:
            return result
        # Skip changing the purchase when there is room for both actions.
        leg = max(live.clock._reserve_for("move", False), 17.2 if live.guard.pc else 16.5)
        if seconds > _chain_limit(limit,leg):
            return result
    candidate = field_candidate(plan, own, result, alt)
    if not _ranking(alt.get("index"),candidate,alt["probability"],result["count"],
                    dict(alt,original=original,originalProbability=result["probability"]), own):
        raise RuntimeError("备选补位与本次部署候选排序不一致")
    for row in alt["index"]:
        act = row["act"]
        if act["uid"] in plan.benched:
            raise RuntimeError("备选部署包含本轮已撤下的干员")
        field_source(live, own, act["uid"], act["to"])
    cost, _ = preview(candidate)
    if sale:
        limit = _chain_limit(limit,cost)
    live.guard.check()
    left = deadline - perf_counter()
    # Collapsing the shop took up to 1.989 s to the hand press in the
    # archived direct deployments. Native checks still own the final cutoff.
    buffer = 2.2 if getattr(live,"_shop_open",False) else 1
    if not cost + buffer < left <= limit or live.prep_deadline() != deadline:
        return result
    detail = dict(original=original, originalProbability=result["probability"], leftSec=round(left, 4),
                  originalIndex=alt["originalIndex"], selectedIndex=alt["selectedIndex"], fields=alt["fields"],
                  moveSec=cost, bufferSec=buffer, window=window, index=alt["index"])
    if sale:
        detail["afterSale"] = sale
    prior = live.clock._pending
    if prior and prior[:2] == (live.state.round, "move") and prior[2] > left:
        detail["priorMoveLeftSec"] = prior[2]
    key = "fillBeforeBuy" if original["kind"] == "buy" else "fillBeforeRemoval"
    return dict(result, action=candidate, probability=alt["probability"], **{key:detail})
