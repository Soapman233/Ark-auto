"""Optional budget for a paid-shop sale freeing the only hand slot.

No queue is observed. Call once after the ordinary reserve, before Ready
selection. This module neither advances the live clock nor sends a command.
"""
from math import isfinite

from desktop_clock import _AWARDS, _COLD, _OTHER


def _positive(n):
    return type(n) is int and n > 0


def _number(n):
    return type(n) in (int, float) and isfinite(n)


def _paid(shop):
    return (shop.get("rewardPhase") is False and _positive(shop.get("level"))
            and not any(shop.get(k) for k in ("rewardPending","rewardOffer","levelPreview"))
            and isinstance(shop.get("slots"),list) and bool(shop["slots"])
            and any(p and p.get("sold") is False for p in shop["slots"])
            and all(isinstance(p,dict) and (p.get("sold") is True or
                    p.get("sold") is False and _positive(p.get("price")) and p.get("id")
                    and p.get("kind") in ("chess","item")) for p in shop["slots"]))


def _detail(row, command, action_id, seconds, base):
    """Use only pre-decision facts also carried in the logged proposal."""
    state, rnd, alpha = row["state"], row["round"], row["alphaArk"]
    own, match = state["self"],state["match"]
    uid = command["uid"]
    hand, board, rack = own["hand"], own["board"], own["temp"]
    if (row["decision"]!="prep" or not row["commandId"] or not _positive(rnd) or rnd>15
            or not _positive(match["round"]) or match["round"]!=rnd or not match["stageId"]
            or not state["config"]["modeId"].startswith("mode_multi_") or not own["bandId"]
            or command!=dict(name="sell",uid=uid) or not _positive(uid) or alpha["ok"] is not True
            or not _positive(alpha["action"]["uid"]) or alpha["action"]!=dict(kind="sell",uid=uid)
            or not all(isinstance(a,list) for a in (hand,board,rack)) or len(hand)!=10 or len(rack)!=5
            or own["canReady"] is not True or not _positive(own["deployCount"])
            or not _positive(own["deployCap"]) or not own["deployCount"]==own["deployCap"]<=12
            or not _paid(own["shop"]) or not _number(seconds) or not _number(base)):
        return None
    pieces = hand + board + [p for p in rack if p is not None]
    if (not all(isinstance(p,dict) and _positive(p["uid"]) and isinstance(p["id"],str)
                and p["id"] for p in pieces) or len(set(p["uid"] for p in pieces))!=len(pieces)
            or any(p["kind"]!="chess" for p in hand+board)
            or len(board)!=own["deployCount"] or any(p and p["kind"]!="item" for p in rack)):
        return None
    slot, = [i for i,p in enumerate(hand) if p["uid"]==uid]
    card=hand[slot]
    # Harness stable action space: 4 controls, 10 shop actions, hand sales.
    if (card.get("items")!=[] or card["id"] in _AWARDS["rewardSales"]
            or not _positive(action_id) or action_id!=14+slot):
        return None
    floor=26 if rnd in (14,15) else 12
    cold=round(floor+_COLD["sell"],1)
    reserve=round(cold+_OTHER,1)
    if not cold<=base<seconds<=reserve:
        return None
    return dict(uid=uid, handSlot=slot, id=card["id"], baseSec=base, reserveSec=reserve,
                allowanceSec=_OTHER, leftSec=seconds)


def quote(live,seconds,base,*,boss,deployed):
    """Return a narrowly applicable estimate, or None to retain the existing policy."""
    try:
        if live.command.get("name")!="sell" or not _number(seconds) or not _number(base):
            return None
        s,row,view = live.state,live.row,live.model_state
        rnd=s.round
        if (boss is not (rnd in (14,15)) or not base<seconds<=round((26 if boss else 12)+_COLD["sell"]+_OTHER,1)
                or not live.a.multi or live.req.get("mode")!="joint" or live.req.get("device")!="adb"
                or live.clock.pc is not False or live.req.get("finishLayoutOnly")
                or live.clock._pending!=(rnd,"sell",seconds) or live.backend.turn!=(s.game,rnd)
                or live.backend.capabilities.adapter!="alpha-ark" or live.facts.get("screen")!="preparation"
                or live.facts.get("paidShop") is not True or live._shop_open is not True
                or not rnd==s.prep_round==s.clock_round==s.holdings_round==row["round"]
                or row.get("decisionSource") or row.get("state")!=view or "result" in row
                or row["actionId"]!=live.action or row["command"]!=live.command
                or s.dirty_areas or s.reconnecting or s.shop_level_uncertain
                or any(getattr(s,k,None) is not None for k in ("pending_action","pending_equipment_reward",
                       "pending_upgrade_round","pending_opening","pending_mimic_recruit","end_round",
                       "layout_step","layout_before","dirty_rack_slot"))
                or any(getattr(live,k,None) for k in ("facing_pending","_shop_rescan","_unconfirmed_card"))
                or any(live.facts.get(k) for k in ("rewardVisible","rewardPending","equipmentReward",
                                                   "levelPreview","ending","upgradePending","mimic"))):
            return None
        info=_detail(row,live.command,live.action,seconds,base)
        if not info:
            return None
        own,hud=view["self"],live.observed["self"]
        if (s.mode_id!=view["config"]["modeId"] or live.observed["config"]["modeId"]!=s.mode_id
                or live.req.get("modeId") not in (None,"",s.mode_id)
                or live.req.get("stageId") not in (None,"",s.stage_id)
                or live.req.get("commander") not in (None,"",s.band_id)
                or view["match"]["stageId"]!=s.stage_id or live.observed["match"]["stageId"]!=s.stage_id
                or live.observed["match"]["round"]!=rnd or s.band_id!=own["bandId"]
                or hud.get("bandId") not in (None,s.band_id) or hud.get("canReady") is not True
                or not deployed==own["deployCount"]==hud["deployCount"]==hud["deployCap"]
                or not _paid(hud["shop"]) or not s.shop_level==own["shop"]["level"]==hud["shop"]["level"]
                or not all(live.gd.chess(p["id"]) for p in own["hand"]+own["board"])):
            return None
        held=live.track.to_screen(include_overflow=True)["self"]
        if all(held[k]==own[k] for k in ("hand","board","temp")):
            return info
    except (KeyError,TypeError,IndexError,ValueError,AttributeError,OverflowError):
        pass
    return None


def valid_record(row,device):
    """Check a marked substitution. Actual Ready proof remains the joint auditor's job."""
    try:
        mark=row["fullHandSale"]
        if (device!="adb" or row["decisionSource"]!="clock" or row["command"]!={"name":"ready"}
                or row["action"]!="ready" or row["actionId"] is not None
                or not _number(row["timeLeftSec"]) or not _number(mark["leftSec"])
                or abs(row["timeLeftSec"]-mark["leftSec"])>.00501
                or mark["reserveSec"]!=row["reserveSec"] or type(mark["handSlot"]) is not int
                or not _positive(mark["uid"])):
            return False
        return mark==_detail(row,row["proposedCommand"],row["proposedActionId"],mark["leftSec"],mark["baseSec"])
    except (KeyError,TypeError,IndexError,ValueError,AttributeError,OverflowError):
        return False
