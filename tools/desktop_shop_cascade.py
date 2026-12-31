"""Link a paid order to the operator merges caused by subsequent free picks."""
from collections import Counter
from dataclasses import dataclass

import desktop_shop_gear as gear

ERROR = "免费招募合成后未核实干员和返还装备，已暂停，请核对手牌、棋盘和装备栏"


def _selection(row,receipt,mode,stage,band):
    state = row["state"]
    own,match = state["self"],state["match"]
    shop = own["shop"]
    idx = row["command"]["slot"]
    if (state["config"]["modeId"]!=mode or match["stageId"]!=stage or match["round"]!=receipt["round"]
            or own["bandId"]!=band or own["funds"]!=receipt["fundsBefore"]
            or shop["level"]!=receipt["shopLevel"] or shop["rewardPhase"] is not True
            or shop["rewardPending"] is not True):
        return False
    offers = shop["rewardOffer"]["slots"]
    slots = shop["slots"]
    if not isinstance(offers,list) or not isinstance(slots,list):
        return False

    def free(p):
        return (isinstance(p,dict) and p.get("kind")=="chess" and p.get("sold") is False
                and type(p.get("price")) is int and p["price"]==0 and p.get("id"))

    # Some adapters preserve the raw shop and compact the offer. Others
    # clear the shop and pad the offer back out to the original indices.
    if slots:
        if ([p["id"] for p in slots if free(p)]!=[free(p) for p in offers]):
            return False
        return free(slots[idx])==receipt["id"]
    return free(offers[idx])==receipt["id"]


def pick(row,receipt,order,mode,stage,band):
    """Use a command ID per pick. Several consecutive pages can have the same slot and ID."""
    cmd = row.get("command") or {}
    cid,ident = row.get("commandId"),receipt.get("id")
    if (not isinstance(cid,str) or not cid or not isinstance(ident,str) or not ident
            or cmd.get("name")!="reward" or type(cmd.get("slot")) is not int
            or type(receipt.get("slot")) is not int or receipt["slot"]!=cmd["slot"] or cmd["slot"]<0
            or type(receipt.get("screenSlot")) is not int or receipt["screenSlot"]<0
            or receipt.get("submitted") is not True or receipt.get("kind")!="chess"
            or type(row.get("round")) is not int or row["round"]!=order["round"]):
        raise ValueError("unbound reward")
    for key,n in (("price",0),("fundsBefore",order["fundsBefore"]-order["price"]),
                  ("round",order["round"]),("shopLevel",order["shopLevel"])):
        if type(receipt.get(key)) is not int or receipt[key]!=n:
            raise ValueError("unbound reward")
    if not _selection(row,receipt,mode,stage,band):
        raise ValueError("unbound offer")
    return dict(commandId=cid,id=ident,slot=cmd["slot"],screenSlot=receipt["screenSlot"])


@dataclass
class Plan:
    returns: gear.Return
    counts: dict
    merges: list
    proof: dict = None


def project(own,order,elite,picks,lookup=None):
    """Rebuild the order once. The native ledger stays dirty across free pages."""
    if not picks:
        return None
    bases = {p["id"] for p in gear._pieces(own) if p.get("items")}
    bases.intersection_update(r["id"] for r in picks)
    if not bases:
        return None
    used = gear._sources(own,order["id"],elite) if elite else []
    skips = {p["uid"] for p in used}
    roster = {key:[p for p in own[key] if p and p["uid"] not in skips and p.get("kind")=="chess"]
              for key in ("hand","board")}
    if elite:
        roster[elite["area"]].append(dict(id=elite["id"]))
    else:
        roster["hand"].append(dict(id=order["id"]))
    merges = []
    for reward in picks:
        base = reward["id"]
        if base not in bases or not base.endswith("_a"):
            continue
        need = 1 if base=="chess_char_2_18_a" else 2
        copies = [(k,p) for k,area in roster.items() for p in area if p["id"]==base][:need]
        if len(copies)<need:
            roster["hand"].append(dict(id=base))
            continue
        area = "board" if any(k=="board" for k,p in copies) else "hand"
        for key,p in copies:
            roster[key].remove(p)
        gold = base[:-2]+"_b"
        roster[area].append(dict(id=gold))
        if any(p.get("items") for key,p in copies):
            holders = [p for key,p in copies if p.get("items")]
            used.extend(holders)
            merges.append(dict(commandId=reward["commandId"],id=gold,area=area,
                               holders=[p["uid"] for p in holders]))
    if not merges:
        return None
    affected = {r["id"] for r in merges}
    affected.update(g[:-2]+"_a" for g in tuple(affected))
    counts = {key:{i:sum(p["id"]==i for p in area) for i in sorted(affected)}
              for key,area in roster.items()}
    return Plan(gear.project_rows(own,used,lookup),counts,merges)


def prepare(live,ticket):
    hand = ticket.hand
    if not ticket.reward:
        return
    if not ticket.picks:
        if any(p.get("items") for p in gear._pieces(hand.initial)):
            raise RuntimeError(ERROR)
        return
    try:
        hand.cascade = project(hand.initial,ticket.order,hand.gain.target if hand.gain else None,
                               ticket.picks,getattr(live.gd,"item",None))
        if hand.cascade or hand.gain and hand.gain.gear:
            # A gift from a different pick could replace a missing return.
            # Neither the final icon nor the expected count establishes its origin.
            for ident in {hand.operator,*(r["id"] for r in ticket.picks)}:
                if gear._also_grants(live.gd,ident) or (ident.endswith("_a")
                        and gear._also_grants(live.gd,ident[:-2]+"_b")):
                    raise RuntimeError(ERROR)
    except (KeyError,ValueError,TypeError,AttributeError,IndexError) as exc:
        raise RuntimeError(ERROR) from exc


def _counts(plan,own):
    for area,expected in plan.counts.items():
        seen = Counter(p["id"] for p in own[area] if p and p.get("kind","chess")=="chess" and p.get("id"))
        if any(seen[k]!=n for k,n in expected.items()):
            raise RuntimeError(ERROR)


def observe(ticket,scan,eligible):
    plan = ticket.hand.cascade
    if (scan.get("round")!=ticket.turn[1] or scan.get("stageId")!=ticket.turn[3]
            or scan.get("funds")!=ticket.order["fundsBefore"]-ticket.order["price"]
            or scan.get("boardSource")!="screen" or not isinstance(scan.get("board"),list)
            or not isinstance(scan.get("hand"),list)):
        raise RuntimeError(ERROR)
    _counts(plan,scan)
    seen = []
    for area,counts in plan.counts.items():
        for row in scan[area]:
            ident = row.get("id")
            if ident not in counts:
                continue
            if not eligible(row,ident,area):
                raise RuntimeError(ERROR)
            pos = [row["row"],row["col"]] if area=="board" else [row["screenSlot"]]
            seen.append(dict(area=area,pos=pos,id=ident))
    proof = dict(merges=plan.merges,seen=seen,rack=gear.observe(plan.returns,scan))
    if not valid(plan,proof,dict(boardSource="screen",reads={"hand","board","temp"})):
        raise RuntimeError(ERROR)
    return proof


def reconcile(original,track,scan,kwargs,ticket,proof):
    plan = ticket.hand.cascade
    before = track.to_screen(include_overflow=True)["self"]
    initial = ticket.hand.initial
    if gear._worn(before)!=gear._worn(initial) or gear._rack(before)!=plan.returns.prior:
        raise RuntimeError(ERROR)

    def checked(after):
        _counts(plan,after)
        gear.check_after(plan.returns,proof["rack"],after)

    return gear.checked_commit(original,track,scan,kwargs,checked)


def finish(ticket,result):
    plan = ticket.hand.cascade
    if not plan:
        return
    if not valid(plan,plan.proof,result):
        raise RuntimeError(ERROR)
    after = ticket.hand.track.to_screen(include_overflow=True)["self"]
    _counts(plan,after)
    gear.check_after(plan.returns,plan.proof["rack"],after)
    result["purchaseReturns"] = plan.proof


def valid(plan,proof,result):
    if (not isinstance(proof,dict) or proof.get("merges")!=plan.merges
            or result.get("boardSource")!="screen" or result.get("rackSlots") is not None
            or not {"hand","board","temp"}.issubset(result["reads"])
            or not isinstance(proof.get("seen"),list)
            or not gear.valid_rack(plan.returns,proof.get("rack"))):
        return False
    if any(type(uid) is not int for step in proof["merges"] for uid in step["holders"]):
        return False
    counts = {k:Counter() for k in plan.counts}
    locations = set()
    for row in proof["seen"]:
        if not isinstance(row,dict):
            return False
        key,pos,ident = row.get("area"),row.get("pos"),row.get("id")
        if (key not in ("hand","board") or not isinstance(pos,list)
                or len(pos)!=(2 if key=="board" else 1)
                or any(type(n) is not int or n<0 for n in pos) or key=="hand" and pos[0]>=10
                or (key,*pos) in locations or not isinstance(ident,str) or ident not in plan.counts[key]):
            return False
        locations.add((key,*pos))
        counts[key][ident]+=1
    return all(all(counts[key][i]==n for i,n in area.items()) for key,area in plan.counts.items())
