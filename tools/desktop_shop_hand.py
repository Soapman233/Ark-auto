"""Bind a joint operator purchase to the bench, without reusing the model's prediction."""
from copy import deepcopy
from dataclasses import dataclass
from math import isfinite

import desktop_shop_elite as elite
import desktop_shop_cascade as cascade
from desktop_bench import source_slot

ERROR = "购买后未核实原空格内的新干员，已暂停，请核对手牌和余额"


def _roster(own):
    hand = own.get("hand")
    if not isinstance(hand,list) or len(hand)!=10:
        raise ValueError("missing hand")
    areas = (hand,own.get("board",[]),own.get("temp",[]))
    if not all(isinstance(area,list) for area in areas):
        raise ValueError("invalid roster")
    pieces = [p for area in areas for p in area if p is not None]
    if any(not isinstance(p,dict) or type(p.get("uid")) is not int or p["uid"]<=0
           or not isinstance(p.get("id"),str) or not p["id"] for p in pieces):
        raise ValueError("unread piece")
    uids = {p["uid"] for p in pieces}
    if len(uids)!=len(pieces):
        raise ValueError("duplicate uid")
    return next((i for i in reversed(range(10)) if hand[i] is None),-1), uids


@dataclass
class Hand:
    reader: object
    track: object
    operator: str
    slot: int
    uids: set
    route: str
    prior: tuple
    gain: object
    empty: bool = False
    uid: int = 0
    last_image: object = None
    initial: dict = None
    cascade: object = None


def plan(live,order):
    if order["kind"] != "chess":
        return None
    try:
        track = live.track
        actual = track.to_screen(include_overflow=True)["self"]
        slot,uids = _roster(actual)
        if any(v["self"]["hand"]!=actual["hand"] for v in (live.model_state,live.row["state"])):
            raise ValueError("inconsistent hand")
        if track._handslot("chess")!=slot:
            raise ValueError("inconsistent free slot")
        operator = live.tactic_chess_purchase(order["id"]) or order["id"]
        # A merge may consume cards on the board. Queued gains need the native
        # inventory scan and must never be certified from the expected cell.
        sources = track.merge_chess_sources(operator)
        gain = elite.plan(live,actual,order,operator,sources)
        if slot<0:
            route = "queue"
        elif any(actual["temp"][5:]):
            # Hidden copies can also participate in merges. The recorded
            # model state only contains the five visible item cells.
            route = "uncertain"
        elif sources:
            route = "merge"
        else:
            route = "bench"
        if route=="bench" and operator!=order["id"]:
            route = "upgrade"
        initial = {key:deepcopy(actual[key]) for key in ("hand","board","temp")}
        if any((initial[key][:5] if key=="temp" else initial[key])!=state["self"].get(key) for key in ("board","temp")
               for state in (live.model_state,live.row["state"])):
            raise ValueError("unbound inventory")
        return Hand(live.reader,track,operator,slot,uids,route,_copies(actual,operator),gain,initial=initial)
    except (KeyError,ValueError,TypeError,AttributeError,IndexError) as exc:
        raise RuntimeError("购买前手牌与本局记录不一致，未提交交易") from exc


def _copies(own,operator):
    return tuple(i for i,p in enumerate(own["hand"]) if p and p.get("id")==operator)


def _matches(row,index,operator):
    return (isinstance(row,dict) and type(row.get("screenSlot")) is int and row["screenSlot"]==index
            and row.get("status")=="occupied" and row.get("source")=="bench" and row.get("id")==operator
            and row.get("candidateIds")==[operator] and _confidence(row.get("confidence")))


def _unchanged(hand,image):
    return all(_matches(source_slot(hand.reader,image,i,view="shopExpanded"),i,hand.operator)
               for i in hand.prior)


def selection(order,purchase,image):
    """Called only on the native selection frame, before the first shop click."""
    from desktop_shop_debit import current_epoch
    live = getattr(order,"_shop_owner",None)
    ticket = getattr(live,"_debit_order",None)
    if ticket is not None and not current_epoch(live,ticket):
        return False
    hand = getattr(ticket,"hand",None)
    if hand is None or hand.route!="bench":
        return True
    if (hand.empty or hand.reader is not order.reader or live.reader is not hand.reader
            or live.track is not hand.track or live.row.get("commandId")!=ticket.cid
            or live.state.actions+1!=ticket.actions or image.shape!=(720,1280,3)
            or any(type(purchase.get(k)) is not type(v) or purchase[k]!=v for k,v in ticket.order.items())):
        return False
    live.guard.check()
    row = source_slot(hand.reader,image,hand.slot,view="shopExpanded")
    hand.empty = (isinstance(row,dict) and row.get("status")=="empty" and row.get("id") is None
                  and not row.get("candidateIds") and type(row.get("screenSlot")) is int
                  and row["screenSlot"]==hand.slot and _unchanged(hand,image))
    live.guard.check()
    hand.last_image = image
    return hand.empty and current_epoch(live,ticket)


def submitted(live,ticket):
    hand = ticket.hand
    if hand is None or hand.route!="bench":
        return
    if (not hand.empty or live.track is not hand.track or live.reader is not hand.reader):
        raise RuntimeError(ERROR)
    piece = hand.track.hand[hand.slot]
    if (piece is None or piece.kind!="chess" or piece.id!=hand.operator or type(piece.uid) is not int
            or piece.uid<=0 or piece.uid in hand.uids):
        if "hand" in live.state.dirty_areas:
            hand.route = "uncertain"
            return
        raise RuntimeError(ERROR)
    hand.uid = piece.uid


def observe(live,ticket):
    """Return None only for a retryable visual mismatch. Never change track here."""
    hand = ticket.hand
    if live.reader is not hand.reader or live.track is not hand.track:
        raise RuntimeError(ERROR)
    if hand.route!="bench":
        proof = dict(route=hand.route)
        if hand.gain:
            proof["elite"] = dict(hand.gain.target)
        return proof
    piece = hand.track.hand[hand.slot]
    if (not hand.empty or not hand.uid or piece is None or piece.kind!="chess"
            or piece.id!=hand.operator or piece.uid!=hand.uid):
        if ticket.reward and "hand" in live.state.dirty_areas:
            return dict(route="reward")
        raise RuntimeError(ERROR)
    pair = getattr(hand.reader,"preparation_frame",None)
    if not isinstance(pair,tuple) or len(pair)!=2:
        raise RuntimeError(ERROR)
    view,image = pair
    if (view is not live.observed or image is None or image is hand.last_image
            or image.shape!=(720,1280,3)):
        raise RuntimeError(ERROR)
    hand.last_image = image
    hit = source_slot(hand.reader,image,hand.slot,view="shopExpanded")
    matched = _matches(hit,hand.slot,hand.operator) and _unchanged(hand,image)
    bound,frame = hand.reader.preparation_frame
    if (bound is not view or frame is not image or live.observed is not view
            or live.track is not hand.track or live.track.hand[hand.slot] is not piece
            or piece.uid!=hand.uid or piece.id!=hand.operator):
        raise RuntimeError(ERROR)
    if not matched:
        return None
    return dict(route="bench",slot=hand.slot,uid=hand.uid,id=hand.operator,emptyBefore=True,
                upgraded=False,priorSlots=list(hand.prior),confidence=hit["confidence"])


def _confidence(value):
    return type(value) in (float,int) and isfinite(value) and .8<=value<=1


def rescan(live,ticket,proof):
    """Leave ambiguous gains to the native dirty-hand route before a policy turn."""
    ticket.hand.last_image = None
    cascade.prepare(live,ticket)
    if proof["route"]!="bench" or ticket.hand.cascade:
        if ticket.hand.cascade:
            live.mark_holdings_dirty("board","hand","temp")
        elif ticket.hand.gain and ticket.hand.gain.target["area"]=="board":
            live.mark_holdings_dirty("board","hand")
        else:
            live.mark_holdings_dirty("hand")
        if ticket.hand.gain and ticket.hand.gain.gear:
            live.mark_holdings_dirty("temp")
        live.save()
        live._debit_scan = ticket


def scanned(live,ticket,result,turn):
    if (ticket is not live._debit_scan or turn!=ticket.turn or live.state.actions!=ticket.actions
            or live.clock is not ticket.clock or live.state.holdings_round!=ticket.turn[1]
            or live.facts.get("holdingsApplied") is not True or live.state.dirty_areas
            or live.track is not ticket.hand.track or live.reader is not ticket.hand.reader
            or not isinstance(result.get("reads"),dict) or "hand" not in result["reads"]):
        raise RuntimeError(ERROR)
    cascade.finish(ticket,result)
    elite.finish(live,ticket,result)
    result["purchaseHand"] = ticket.cid
    live._debit_scan = None


def validate(own,order,proof):
    """Match the recorded pre-buy roster to a cell proof or a required native rescan."""
    if not isinstance(proof,dict):
        return False
    try:
        slot,uids = _roster(own)
    except (TypeError,ValueError,AttributeError):
        return False
    mode = proof.get("route")
    if mode=="bench":
        return (slot>=0 and type(proof.get("slot")) is int and proof["slot"]==slot
                and proof.get("emptyBefore") is True and type(proof.get("uid")) is int
                and proof["uid"]>0 and proof["uid"] not in uids and _confidence(proof.get("confidence"))
                and proof.get("upgraded") is False and proof.get("id")==order["id"]
                and proof.get("priorSlots")==list(_copies(own,order["id"]))
                and all(type(i) is int for i in proof["priorSlots"]))
    if mode=="upgrade":
        return slot>=0 and order["id"].endswith("_a")
    if mode=="merge":
        return any(p and p.get("kind")=="chess" and p.get("id")==order["id"]
                   for p in own["hand"]+own.get("board",[]))
    if mode=="queue":
        return slot<0
    return mode=="uncertain" or mode=="reward" and order.get("rewardInterposed") is True
