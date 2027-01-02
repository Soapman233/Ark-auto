"""Require the next ordinary shop read to reconcile an actual paid joint order.

A submitted click and a local tracking update do not establish a debit. This
module sends no commands. Operator delivery has a separate visual check.
"""
from dataclasses import dataclass, field
from math import isfinite
from time import perf_counter

import desktop_shop_hand as hand
import desktop_shop_cascade as cascade

VERIFIED = "shop debit verified"
_PREP = "Screen.ReadPreparation"
_UNRESOLVED = "购买后未核实扣款与原货格已售，已暂停，请手动核对商店和手牌"


def _obj(v):
    return v if isinstance(v, dict) else {}


def _same(data, expected):
    return all(type(data.get(k)) is type(v) and data[k] == v for k,v in expected.items())


def _visible(view, slot, *, source=False):
    unread = view.get("unread", [])
    if not isinstance(unread, list) or not all(isinstance(item,str) for item in unread):
        return False
    path = f"self.shop.slots[{slot}]"
    keys = {"self", "self.funds", "self.shop", "self.shop.level", "match.round", path, path+".sold"}
    if source:
        keys.update(path+"."+k for k in ("price","id","kind"))
    # The aggregate is also emitted for a missing *neighbour*. Sold cards
    # normally have no visible name, type or price.
    if "self.shop.slots" in unread:
        slots = _obj(_obj(view.get("self")).get("shop")).get("slots")
        if not isinstance(slots,list) or not any(c is None and i != slot for i,c in enumerate(slots)):
            return False
    return not keys.intersection(unread)


def quote(view, slot):
    view = _obj(view)
    own, match = _obj(view.get("self")), _obj(view.get("match"))
    shop = _obj(own.get("shop"))
    slots = shop.get("slots")
    if (type(slot) is not int or not isinstance(slots,list) or not 0 <= slot < len(slots)
            or not _visible(view,slot,source=True) or shop.get("rewardPhase") is not False
            or any(shop.get(k) for k in ("rewardOffer","rewardPending","levelPreview"))):
        return None
    c = _obj(slots[slot])
    rnd, level = match.get("round"), shop.get("level")
    price, funds = c.get("price"), own.get("funds")
    if (c.get("sold") is not False or c.get("kind") not in ("chess","item")
            or not isinstance(c.get("id"),str) or not c["id"]
            or any(type(v) is not int for v in (price,funds,rnd,level))
            or not 0 <= price <= funds or level < 1 or rnd < 1):
        return None
    return dict(round=rnd, shopLevel=level, slot=slot,
                id=c["id"], kind=c["kind"], fundsBefore=funds, price=price)


def _turn(s):
    return s.game, s.round, s.mode_id, s.stage_id, s.band_id, s.shop_level


@dataclass(frozen=True)
class _Binding:
    state: object
    reader: object
    track: object
    row: dict
    command: dict
    action: int | None


@dataclass
class Pending:
    order: dict
    cid: str
    turn: tuple
    clock: object
    deadline: float
    observed: dict
    actions: int
    epoch: int
    binding: _Binding
    invalidated: bool = False
    reward: bool = False
    hand: object = None
    picks: list = field(default_factory=list)
    style_timer: tuple = None


def current_epoch(live, ticket):
    epoch = getattr(live, "_desktop_ready_epoch", 0)
    return (type(epoch) is int and epoch >= 0 and type(getattr(ticket,"epoch",None)) is int
            and epoch == ticket.epoch and getattr(ticket,"invalidated",True) is False)


def current_purchase(order, purchase, *, popup=False):
    """Bind both paid clicks to the decision, including items and merges.

    A matching popup only proves agreement with the selection. Both frames
    can already differ from the quote that funded the model's decision.
    """
    try:
        return _bound_purchase(order, purchase, popup)
    except (AttributeError, KeyError, TypeError, ValueError, RuntimeError, OverflowError):
        return False


def _bound_purchase(order, purchase, popup):
    live = getattr(order, "_shop_owner", None)
    ticket = getattr(live, "_debit_order", None)
    selected = getattr(order, "_selected_debit", None)
    if ticket is None:
        if selected is not None:
            return False
        # The native recognizer also runs standalone. A bound desktop order
        # may omit its debit ticket only for a genuinely zero-price listing.
        if live is None:
            return getattr(order, "_paid_window", None) is None
        zero = quote(live.observed, _obj(purchase).get("slot"))
        return bool(zero and zero["price"] == 0 and getattr(order,"expected_price",0) == 0
                    and _same(_obj(purchase),zero))
    if (not isinstance(ticket,Pending) or not current_epoch(live,ticket)
            or selected is not (ticket if popup else None)
            or not _same(_obj(purchase),ticket.order)):
        return False
    binding, state, row = ticket.binding, live.state, live.row
    current = live.prep_deadline()
    slot = ticket.order["slot"]
    return (state is binding.state and live.reader is order.reader is binding.reader
            and live.track is binding.track and live.clock is ticket.clock
            and live.observed is ticket.observed and row is binding.row
            and _turn(state) == ticket.turn and state.clock_round == state.round
            and all(type(n) is int for n in (state.round,state.clock_round,state.game,state.actions,state.shop_level))
            and not getattr(state,"reconnecting",False) and state.actions+1 == ticket.actions
            and _time(current) and _time(ticket.deadline) and perf_counter() < current <= ticket.deadline
            and isinstance(ticket.cid,str) and ticket.cid and row.get("commandId") == ticket.cid
            and row.get("decision") == "prep" and "result" not in row
            and type(row.get("round")) is int and row["round"] == state.round
            and row.get("command") == live.command == binding.command
            and binding.command.get("name") in ("buy","g.buy") and binding.command["slot"] == slot
            and type(live.command["slot"]) is int and type(row["command"]["slot"]) is int
            and row.get("actionId") == getattr(live,"action",None) == binding.action
            and all(quote(v,slot) == ticket.order for v in (live.observed,live.model_state,row.get("state"))))


def record_reward(live,row,receipt):
    p = getattr(live,"_pending_debit",None)
    if p is None or p.hand is None:
        return
    try:
        item = cascade.pick(row,receipt,p.order,*p.turn[2:5])
        if (not current_epoch(live,p) or not p.reward or p.turn!=_turn(live.state) or p.clock is not live.clock
                or p.actions!=live.state.actions or live.track is not p.hand.track
                or live.reader is not p.hand.reader or item["commandId"]==p.cid
                or any(r["commandId"]==item["commandId"] for r in p.picks)):
            raise ValueError("unbound order")
        p.picks.append(item)
    except (KeyError,ValueError,TypeError,AttributeError,IndexError) as exc:
        raise RuntimeError(cascade.ERROR) from exc


def require_clear(live):
    if getattr(live, "_level_ticket", None) is not None:
        from desktop_shop_level import ERROR
        raise RuntimeError(ERROR)
    if getattr(live, "_debit_scan", None) is not None:
        raise RuntimeError(hand.ERROR)
    if getattr(live, "_pending_debit", None) is not None:
        raise RuntimeError(_UNRESOLVED)


def _style_timer(live, order, delivery):
    """Only two ordinary paid chess slots may share a timing class."""
    row = live.row
    if (row.get("decisionSource") != "style" or not delivery or delivery.route != "bench"
            or live.command.get("name") != "buy" or row.get("command") != live.command
            or not isinstance(row.get("commandId"), str) or not row["commandId"]):
        return None
    proposal = _obj(row.get("proposedCommand"))
    index = proposal.get("slot")
    from desktop_clock import PrepClock
    if proposal.get("name") != "buy" or not isinstance(live.clock, PrepClock):
        return None
    timer = live.clock.style_timer(index, order["slot"], live.model_state, live.track)
    if not timer or timer[0] != order["round"] or row.get("timeLeftSec") != round(timer[2], 2):
        return None
    prior = quote(live.observed, index)
    if (prior and prior["kind"] == "chess" and prior["price"] == order["price"]
            and all(quote(v, index) == prior for v in (live.model_state, row["state"]))):
        return timer


def capture(live):
    if getattr(live,"clock",None) is None or not (live.state.mode_id or "").startswith("mode_multi_"):
        return None
    slot = live.command.get("slot")
    order = quote(live.observed,slot)
    if (not order or order["shopLevel"] != live.state.shop_level or order["round"] != live.state.round
            or any(quote(v,slot) != order for v in (live.model_state,live.row.get("state")))):
        raise RuntimeError("未核实购买前的价格、余额和货格，未提交交易")
    if order["price"]:
        epoch = getattr(live, "_desktop_ready_epoch", 0)
        if type(epoch) is not int or epoch < 0:
            raise RuntimeError("当前整备记录不完整，未提交交易")
        delivery = hand.plan(live,order)
        binding = _Binding(live.state,live.reader,live.track,live.row,dict(live.command),getattr(live,"action",None))
        ticket = Pending(order,live.row["commandId"],_turn(live.state),live.clock,
                         live.prep_deadline(),live.observed,live.state.actions+1,epoch,binding,hand=delivery,
                         style_timer=_style_timer(live,order,delivery))
        if not current_epoch(live,ticket):
            raise RuntimeError("购买准备期间整备已中断，未提交交易")
        return ticket


def _invalidate(live):
    ticket = getattr(live, "_pending_debit", None)
    if isinstance(ticket, Pending):
        ticket.style_timer = None
        ticket.invalidated = True
    live.mark_holdings_dirty("board","hand","temp")
    live.save()


def submitted(live, pending, receipt):
    if pending is None or _obj(receipt).get("submitted") is False:
        return
    live._pending_debit = pending
    if (not current_epoch(live,pending) or _obj(receipt).get("submitted") is not True or not _same(receipt,pending.order)
            or type(receipt.get("screenSlot")) is not int
            or receipt["screenSlot"] < 0 or live.row.get("commandId") != pending.cid
            or live.state.actions != pending.actions or _turn(live.state) != pending.turn):
        _invalidate(live)
        raise RuntimeError(_UNRESOLVED)
    pending.order["screenSlot"] = receipt["screenSlot"]
    try:
        hand.submitted(live,pending)
    except Exception:
        _invalidate(live)
        raise


def _check(live,p):
    from desktop_recovery import _remaining
    left = _remaining(live,live.guard.check)
    deadline = live.prep_deadline()
    if (not current_epoch(live,p) or live._pending_debit is not p or live.clock is not p.clock or _turn(live.state) != p.turn
            or live.state.actions != p.actions or (not p.reward and live.row.get("commandId") != p.cid)
            or not all(type(t) in (int,float) and isfinite(t) for t in (left,deadline,p.deadline))
            or left <= 0 or deadline > p.deadline):
        raise RuntimeError(_UNRESOLVED)
    p.deadline = deadline
    return left


def before_scan(live,p,view):
    from desktop_recovery import _remaining, _ready_reserve
    left = _remaining(live,live.guard.check)
    deadline = live.prep_deadline()
    if (not current_epoch(live,p) or live._debit_scan is not p or _turn(live.state)!=p.turn or live.clock is not p.clock
            or view is not p.observed or view is not live.observed
            or live.track is not p.hand.track or live.reader is not p.hand.reader
            or live.state.actions!=p.actions or "hand" not in live.state.dirty_areas
            or not _time(left) or not _time(deadline) or deadline>p.deadline or left<=_ready_reserve(live)):
        raise RuntimeError(hand.ERROR)
    p.deadline = deadline


def after_scan(live,p,result):
    from desktop_recovery import _remaining, _MIN_READY
    left = _remaining(live,live.guard.check)
    deadline = live.prep_deadline()
    if not current_epoch(live,p) or not _time(left) or left<=_MIN_READY or not _time(deadline) or deadline>p.deadline:
        raise RuntimeError(hand.ERROR)
    hand.scanned(live,p,result,_turn(live.state))


def _outcome(p,view):
    own, match = _obj(view.get("self")), _obj(view.get("match"))
    shop, q = _obj(own.get("shop")), p.order
    _,rnd,mode,stage,band,level = p.turn
    if (view is p.observed or not _same(match,dict(round=rnd,stageId=stage))
            or _obj(view.get("config")).get("modeId") != mode or own.get("bandId") not in (None,band)
            or shop.get("levelPreview") or shop.get("level") not in (None,level)):
        raise RuntimeError(_UNRESOLVED)
    p.observed = view
    paid = q["fundsBefore"]-q["price"]
    if not _same(own,dict(funds=paid)) or "self.funds" in (view.get("unread") or []):
        return None
    if shop.get("rewardPhase") is True and (shop.get("rewardOffer") or shop.get("rewardPending")):
        return "reward"
    slots, i = shop.get("slots"), q["slot"]
    if (_same(shop,dict(level=level,rewardPhase=False)) and not shop.get("rewardOffer")
            and not shop.get("rewardPending") and isinstance(slots,list) and i < len(slots)
            and _visible(view,i) and _obj(slots[i]).get("sold") is True):
        return "sold"


def read(live,entry,native):
    p = getattr(live,"_pending_debit",None)
    if p is None or entry != _PREP:
        return native(entry)
    try:
        from desktop_recovery import _ready_reserve
        _check(live,p)
        failure = _UNRESOLVED
        for count in (1,2):
            started = perf_counter()
            result = native(entry)
            left = _check(live,p)
            outcome = _outcome(p,live.observed)
            if outcome == "reward":
                p.reward = True
                return result  # Keep the order open across free picks.
            if outcome == "sold" and p.hand:
                evidence = hand.observe(live,p)
                left = _check(live,p)
                if evidence is None:
                    failure = hand.ERROR
                    outcome = None
            if outcome == "sold":
                proof = dict(p.order,sourceCommandId=p.cid,modeId=p.turn[2],stageId=p.turn[3],
                             fundsAfter=live.observed["self"]["funds"],sold=True,reads=count,
                             rewardInterposed=p.reward)
                if p.hand:
                    if p.picks:
                        proof["recruits"] = list(p.picks)
                    proof["hand"] = evidence
                    hand.rescan(live,p,evidence)
                if not current_epoch(live,p):
                    raise RuntimeError(_UNRESOLVED)
                live.log(dict(screen="preparation",round=p.turn[1],decision=VERIFIED,result=proof))
                if not current_epoch(live,p):
                    raise RuntimeError(_UNRESOLVED)
                if p.hand:
                    from desktop_sale_guard import confirmed_delivery
                    confirmed_delivery(live,p,evidence)
                    # Both reads belong to one submitted order. Charge the wait
                    # only if that same order reaches direct bench delivery.
                    if (p.style_timer is not None and not p.reward and not p.picks and not p.hand.cascade
                            and p.hand.route == evidence["route"] == "bench" and not live.state.dirty_areas
                            and getattr(live, "_debit_scan", None) is None and p.clock is live.clock):
                        p.clock.confirm_style_buy(p.style_timer, p.cid, p.order)
                live._pending_debit = None
                return result
            if count == 2 or left <= _ready_reserve(live) + max(4.5,perf_counter()-started+1):
                break
            _check(live,p)
        raise RuntimeError(failure)
    except Exception:
        # The native ledger may already contain a predicted gain. Invalidate
        # it even if the read, focus guard or stop check raised.
        _invalidate(live)
        raise


def _time(value):
    return type(value) in (int,float) and isfinite(value) and value > 0


def audit(rows, mode, end, *, require_hand=False, require_elite=False, require_gear=False, require_cascade=False):
    """Pair each paid submission with one ordered proof in the same session."""
    from desktop_shop_elite import valid_receipt
    from desktop_phase_watch import is_break
    require_gear = require_gear or require_cascade
    require_elite = require_elite or require_gear
    picks,plan = [],None
    require_hand = require_hand or require_elite
    pending = scan = own = delivered = None
    used = set()
    previous = 0
    for row in rows:
        kind, t = row.get("decision"), row.get("t")
        result, cmd = _obj(row.get("result")), _obj(row.get("command"))
        if is_break(row) and (pending or scan or kind=="prep" and cmd.get("name") in ("buy","g.buy")):
            return False
        if scan is not None:
            if (not _time(t) or t<previous or not _time(end) or t>end or row.get("error")
                    or not _same(row,dict(round=scan["round"])) or "command" in row or "commandId" in row):
                return False
            previous = t
            if (kind!="holdings refresh" or row.get("screen")!="preparation"
                    or result.get("purchaseHand")!=scan["sourceCommandId"]
                    or result.get("applied",True) is not True or "hand" not in _obj(result.get("reads"))):
                return False
            if require_cascade:
                if plan is not None:
                    if not cascade.valid(plan,result.get("purchaseReturns"),result):
                        return False
                    if "rack" in _obj(result.get("purchaseElite")):
                        return False
                elif "purchaseReturns" in result:
                    return False
            if require_elite and not valid_receipt(own,scan,delivered,result,require_gear=require_gear and plan is None):
                return False
            scan = None
            continue
        if require_cascade and "purchaseReturns" in result:
            return False
        if (require_hand and "purchaseHand" in result) or (require_elite and "purchaseElite" in result):
            return False
        if pending is not None:
            if (not _time(t) or t < previous or not _time(end) or t > end
                    or not _same(row,dict(round=pending["round"])) or row.get("error")):
                return False
            previous = t
            if kind == VERIFIED:
                if (row.get("screen") != "preparation" or "commandId" in row or "command" in row
                        or not _same(result,pending) or type(result.get("reads")) is not int
                        or result["reads"] not in (1,2)):
                    return False
                if require_hand and pending["kind"]=="chess":
                    if not hand.validate(own,pending,result.get("hand")):
                        return False
                    delivered = result["hand"]
                    if require_cascade:
                        if result.get("recruits",[])!=picks:
                            return False
                        try:
                            plan = cascade.project(own,pending,delivered.get("elite"),picks)
                        except (ValueError,TypeError,KeyError,AttributeError,IndexError,OSError):
                            return False
                    if delivered["route"]!="bench" or plan is not None:
                        scan = pending
                    elif require_elite and "elite" in delivered:
                        return False
                elif require_hand and "hand" in result:
                    return False
                pending = None
                continue
            if kind == "recruitment reward":
                receipt = _obj(result.get("receipt"))
                if not _same(receipt,dict(price=0,round=pending["round"],submitted=True,
                                          fundsBefore=pending["fundsAfter"])):
                    return False
                if require_cascade and pending["kind"]=="chess":
                    try:
                        item = cascade.pick(row,receipt,pending,mode,pending["stageId"],own["bandId"])
                    except (ValueError,TypeError,KeyError,AttributeError,IndexError):
                        return False
                    if item["commandId"] in used:
                        return False
                    used.add(item["commandId"])
                    picks.append(item)
                pending["rewardInterposed"] = True
                continue
            if require_cascade and picks and kind=="holdings refresh":
                return False
            if kind in ("shop observation warning","holdings refresh") and "command" not in row:
                continue
            return False
        if kind == VERIFIED:
            return False
        if kind != "prep" or cmd.get("name") not in ("buy","g.buy"):
            continue
        if result.get("submitted") is False and result.get("reason") == "sold":
            continue
        state, cid = _obj(row.get("state")), row.get("commandId")
        q = quote(state,cmd.get("slot"))
        stage = _obj(state.get("match")).get("stageId")
        if (not q or result.get("submitted") is not True or not _same(result,q)
                or not _same(row,dict(round=q["round"])) or not _time(t)
                or not isinstance(cid,str) or not cid or cid in used
                or type(result.get("screenSlot")) is not int or result["screenSlot"] < 0
                or _obj(state.get("config")).get("modeId") != mode or not isinstance(stage,str) or not stage):
            return False
        used.add(cid)
        if q["price"] > 0:
            previous = t
            own = state["self"]
            picks,plan = [],None
            pending = dict(q,screenSlot=result["screenSlot"],sourceCommandId=cid,modeId=mode,
                           stageId=stage,fundsAfter=q["fundsBefore"]-q["price"],
                           sold=True,rewardInterposed=False)
    return pending is None and scan is None
