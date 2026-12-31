"""Account for gear detached by a paid operator merge. No screen actions here."""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path

ERROR = "合成后装备去向不明，已暂停，请核对原干员和五格装备栏"
BEFORE = "无法核实合成后的装备容量或来源，未提交购买，请先整理装备栏"


def _rack(own):
    rows = own["temp"]
    if (not isinstance(rows,list) or len(rows)!=5
            or any(p is not None and (p.get("kind")!="item" or not p["id"]) for p in rows)):
        raise ValueError("unread equipment row")
    return tuple(p["id"] if p is not None else None for p in rows)


def _pieces(own):
    return [p for area in ("hand","board") for p in own[area] if p and p.get("kind")=="chess"]


def _worn(own):
    return {p["uid"]:(p["id"],tuple(p["items"])) for p in _pieces(own) if p.get("items")}


def _sources(own,base,target):
    # Same order as Track.merge_chess_sources. Hidden queues are blocked upstream.
    result = []
    for area in ("hand","board"):
        rows = [p for p in own[area] if p and p["id"]==base and p.get("kind")=="chess"]
        if len(rows)<target[area]:
            raise ValueError("missing merge source")
        result.extend(rows[:target[area]])
    return result


def _upgrade(ident,lookup):
    # A detached item is stowed, not newly acquired. The native merge pass
    # combines identical items only. Cross-item fusions require a separate gain.
    if lookup is None:
        catalog = Path(__file__).resolve().parents[1]/".runtime/ark-full/ArkHarness/data/catalog-newsim.json"
        lookup = json.loads(catalog.read_text(encoding="utf-8"))["raw"]["items"].get
    rec = lookup(ident)
    if not rec:
        raise ValueError("unknown gear")
    if rec.get("mergeable") is not True or rec.get("isGolden") or rec.get("itemType")!="EQUIP":
        return None
    out = rec.get("upgradeChessId") or rec.get("goldenId")
    if rec.get("upgradeNum")!=2 or not out or not (lookup(out) or {}).get("isGolden"):
        raise ValueError("unknown recipe")
    return out


@dataclass(frozen=True)
class Return:
    sources: tuple
    prior: tuple
    survivors: dict
    expected: Counter


def _project(own,base,target,lookup=None):
    return project_rows(own,_sources(own,base,target),lookup)


def project_rows(own,rows,lookup):
    items = [item for p in rows for item in p.get("items",[])]
    if not items:
        return None
    prior = _rack(own)
    survivors = _worn(own)
    for p in rows:
        survivors.pop(p["uid"],None)
    worn = Counter(i for _,ids in survivors.values() for i in ids)
    expected = Counter(i for i in (*prior,*items) if i)
    for ident,n in list(expected.items()):
        if n+worn[ident]<2:
            continue
        gold = _upgrade(ident,lookup)
        if gold:
            if worn[ident]:
                # A rack scan cannot certify an item leaving a surviving operator.
                raise ValueError("unobserved equipment change")
            expected[ident] %= 2
            expected[gold] += n//2
    if sum(expected.values())>5:
        raise ValueError("rack overflow")
    return Return(tuple((p["uid"],tuple(p.get("items",[]))) for p in rows),prior,survivors,+expected)


def _also_grants(gd,elite):
    # A gift can be identical to a missing return. A receipt for the paid
    # merge alone cannot attribute the two, even with all five cells read.
    for key in gd.chess(elite).get("garrisonIds") or ():
        effect = gd.garrison(key) or {}
        if (effect.get("eventType")=="SERVER_GAIN"
                and "EQUIP" in (effect.get("effectKey") or effect.get("effectType") or "")):
            return True
    return False


def plan(live,own,base,target,sources):
    if not sources:
        return None
    try:
        pending = _project(own,base,target,getattr(live.gd,"item",None))
        recorded = (live.model_state,live.row["state"])
        if any(_project(state["self"],base,target,getattr(live.gd,"item",None))!=pending
               for state in recorded):
            raise ValueError("source changed")
        if pending is None and not any(getattr(s["piece"],"items",None) for s in sources):
            return None
        actual = tuple((s["piece"].uid,tuple(i.id for i in s["piece"].items)) for s in sources)
        if not pending or pending.sources!=actual:
            raise ValueError("source changed")
        if _also_grants(live.gd,target["id"]):
            raise RuntimeError("本次合成还会触发赠装，无法单独核实返还，未提交购买")
        return pending
    except (KeyError,TypeError,ValueError,IndexError,AttributeError) as exc:
        raise RuntimeError(BEFORE) from exc


def observe(pending,scan):
    slots = scan.get("temp")
    if scan.get("rackSlots") is not None or not isinstance(slots,list) or len(slots)!=5:
        raise RuntimeError(ERROR)
    seen = {}
    for row in slots:
        if not isinstance(row,dict):
            raise RuntimeError(ERROR)
        i,ident = row.get("screenSlot"),row.get("id")
        if type(i) is not int or not 0<=i<5 or i in seen:
            raise RuntimeError(ERROR)
        if row.get("status")=="empty":
            if ident is not None or row.get("candidateIds")!=[]:
                raise RuntimeError(ERROR)
        elif (row.get("status")!="occupied" or not isinstance(ident,str) or not ident
              or row.get("candidateIds")!=[ident] or row.get("source") not in (None,"details")):
            raise RuntimeError(ERROR)
        seen[i] = ident
    if Counter(x for x in seen.values() if x)!=pending.expected:
        raise RuntimeError(ERROR)
    return [seen[i] for i in range(5)]


def check_after(pending,seen,own):
    if tuple(seen)!=_rack(own) or pending.survivors!=_worn(own):
        raise RuntimeError(ERROR)


def reconcile(original,track,scan,kwargs,ticket,seen):
    gain = ticket.hand.gain
    before = track.to_screen(include_overflow=True)["self"]
    try:
        current = _project(before,ticket.order["id"],gain.target,track.gd.item)
    except (KeyError,TypeError,ValueError,AttributeError,IndexError) as exc:
        raise RuntimeError(ERROR) from exc
    if current!=gain.gear:
        raise RuntimeError(ERROR)
    return checked_commit(original,track,scan,kwargs,lambda own:check_after(gain.gear,seen,own))


def checked_commit(original,track,scan,kwargs,check):
    # Only this uncommon route needs rollback if the native assignment loses
    # a different operator's gear. Share the immutable catalog.
    saved = deepcopy(vars(track),{id(track.gd):track.gd})
    try:
        result = original(track,scan,**kwargs)
        if result.get("applied") is True:
            check(track.to_screen(include_overflow=True)["self"])
        return result
    except Exception:
        vars(track).clear()
        vars(track).update(saved)
        raise


def valid_rack(pending,seen):
    return (isinstance(seen,list) and len(seen)==5
            and all(x is None or isinstance(x,str) and x for x in seen)
            and Counter(x for x in seen if x)==pending.expected)


def valid(own,base,target,proof,result):
    try:
        pending = _project(own,base,target)
        if pending is None:
            return "rack" not in proof
        seen = proof.get("rack")
        return ("temp" in result["reads"] and result.get("rackSlots") is None
                and valid_rack(pending,seen))
    except (KeyError,ValueError,TypeError,AttributeError,IndexError,OSError):
        return False
