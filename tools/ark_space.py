"""Training-only review of full hands before a gift, and the actual alternatives before End."""
from argparse import ArgumentParser
from collections import Counter
from functools import lru_cache
from itertools import accumulate
from math import isfinite
from pathlib import Path
import json
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_guard_end as end
import ark_guard_point as point
import ark_life_roster as roster
from ark_guard_end import digest, expansion, read, require, retain, shield
from ark_overflow_trial import GRANTS

DATA = "247e05382bd8433296f90e9e1536b365ba510590ee415dc37c4e3a745eb760a6"
PREVIOUS = "704ce4e9dd9400cb7ec848c557245dbb918665be430b80aeedc8d00aeb911a28"


def bound_cards(cards,ti):
    """Receipt order is temp, hand, board. Unit tensors are board, hand, temp."""
    seen = set()
    by_pointer = {}
    for z in (1,2,3):
        group = [(u,k) for u,k,zone in cards if zone==z]
        rows = [(i,v[1]) for i,v in enumerate(ti) if v[0]==1 and v[11]==z]
        require([k for _,k in group]==[k for _,k in rows],"Receipt/tensor slot mismatch")
        for rank,((uid,code),(p,_)) in enumerate(zip(group,rows),1):
            require(type(uid) is int and uid>0 and uid not in seen,"Unbound UID")
            seen.add(uid)
            slot = None
            if z==1 and 1<=ti[p][5]<=36:
                r,c = divmod(ti[p][5]-1,9)
                slot = f"{r+9},{c+2}"
            elif z==2 and len(group)==10:
                slot = rank
            by_pointer[p] = dict(uid=uid,code=code,zone=z,ordinal=rank,slot=slot)
    require(len(seen)==len(cards)==sum(t[0]==1 for t in ti),"Missing unit")
    return by_pointer


@lru_cache(maxsize=1)
def sale_effects():
    entries = read(point.labels.board.CHESS.parent/"garrisons.json")
    return {code for code,unit in roster.catalog().items()
            if any(entries[g]["eventType"]=="SERVER_CHESS_SOLD" for g in unit.get("garrisonIds",[]))}


def choices(obs,bindings,cores,side_effect):
    """Candidate enumeration only. No policy permission to sell, regardless of score."""
    ti,tf,kinds,ptr,ids,scores,_,_ = obs
    require(kinds.count(0)==1 and all(map(isfinite,scores)) and
            len(kinds)==len(ptr)==len(ids)==len(scores),"Bad economic observation")
    sales,fields = [],[]
    for i,t in enumerate(kinds):
        if t not in (2,6) or not ids[i]:
            continue
        p,o = ptr[i]
        require(p in bindings and o==-1 and ti[p][:2]==(1,ids[i]),"Ambiguous sale/field")
        u = bindings[p]
        if t==6:
            require(u["zone"]==2,"Not a hand deployment")
            fields.append(dict(u,index=i))
            continue
        f = tf[p]
        if u["zone"]!=2 or ids[i] in cores or ids[i] in side_effect or any(ti[p][2:5]):
            continue
        if any(f[k] for k in (0,4,5,10,17,18)):
            continue
        tier = point._amount(f[1],6)
        require(1<=tier<=6,"Unknown tier")
        sales.append(dict(u,index=i,tier=tier,pair=f[2]>.5 or bool(f[3]),
                          price=point._amount(f[8],6),score=scores[i]))
    sales.sort(key=lambda x:(x["pair"],x["tier"],-x["score"],x["index"]))
    return dict(end=kinds.index(0),count=len(kinds),fields=fields,bench=kinds.count(7),sales=sales)


def options(sales,need,*,strict):
    require(type(need) is int and need>0,"Not a deficit")
    eligible = [s for s in sales if not strict or (s["tier"]<=3 and not s["pair"])]
    require(len({s["uid"] for s in eligible})==len(eligible),"Duplicate target")
    return eligible[:need] if len(eligible)>=need else []


def singles(before,book):
    count = Counter(book[k][0] for _,k,z in before["cards"] if k in book)
    return [u for u,k,z in before["cards"] if k in book and count[book[k][0]]==1 and z in (1,2)]


def available(snapshot,grant):
    temp = sum(z==3 for _,_,z in snapshot["cards"])
    require(type(snapshot["room"]) is int and 0<=snapshot["room"]<=10,"Missing room")
    return temp<=snapshot["room"]<temp+grant


def point_data(folder,j,record,book,*,grant=None):
    obs = point._inputs(folder,j)
    ti,tf,_,_,_,_,_,fp = obs
    cards = bound_cards(record["cards"],ti)
    count_temp = sum(t["zone"]==3 for t in cards.values())
    require(point._amount(tf[0][9],10)==record["room"] and ti[0][3:5]==(record["round"],1)
            and point._amount(tf[0][26],5)==count_temp,"Incorrect room or phase")
    details = dict(step=j,gold=record["gold"],room=record["room"],temp=count_temp,
                   offers=record["offers"],fingerprint=fp,cores=[u for u in cards.values()
                   if u["uid"] in singles(record,book)],**choices(obs,cards,book,sale_effects()))
    if grant is not None:
        idx,item = grant
        a = json.loads(record["act"])
        p,t = obs[3][idx]
        require(obs[2][idx]==8 and obs[6][idx]==item and 0<t<len(ti) and ti[t][:2]==(4,item)
                and p in cards and cards[p]["uid"]==a["target"] and a["kind"]=="equip",
                "Unbound gift")
        details.update(item=item,itemUid=a["item"],selected=idx,target=cards[p],grant=GRANTS[item])
    return details


def review_arm(folder,q,arm,book):
    _,ops,finish = retain.receipts(folder,q["seed"])
    clocks = {t["step"]:t["ns"] for t in retain.raw(folder,b"ARK_COST ")}
    sizes = (n for n, in struct.iter_unpack("<i",(folder/"kc.i32").read_bytes()))
    offsets = list(accumulate(sizes,initial=0))
    selected = (folder/"a.i16").read_bytes()
    items = (folder/"cI.u16").read_bytes()
    ct = (folder/"ct.u8").read_bytes()
    rows = []
    for r,stage in finish.items():
        if not q["round"]<=r<=14:
            continue
        ids = [j for j,(a,b) in ops.items() if a["round"]==r]
        j = ids[-1]
        before = ops[j][0]
        early = []
        for i in ids:
            a,b = ops[i]
            if i<=q["step"] or json.loads(a["act"])["kind"]!="equip" or not singles(a,book):
                continue
            idx, = struct.unpack_from("<h",selected,2*i)
            k = offsets[i]+idx
            require(offsets[i]<=k<offsets[i+1] and ct[k]==8,"Not equipment")
            item, = struct.unpack_from("<H",items,2*k)
            if item not in GRANTS or not available(a,GRANTS[item]):
                continue
            record = point_data(folder,i,a,book,grant=(idx,item))
            # Outcome-only annotations. Never used to rank candidates.
            record.update(applied=b["ok"],overAfter=sum(z==3 for _,_,z in b["cards"])>b["room"],
                          stepsToEnd=j-i,decisionNs=clocks[i],
                          observedNsToEnd=sum(clocks[h] for h in ids if h>=i),
                          observedKinds=dict(Counter(json.loads(ops[h][0]["act"])["kind"]
                                                    for h in ids if i<=h<j)))
            early.append(record)
        risk = end.classify(before,book)
        last = point_data(folder,j,before,book) if risk else None
        if last:
            last.update(decisionNs=clocks[j],need=last["temp"]-last["room"])
        cost = end.lost(stage["layout"],stage["cleanup"],book)
        rows.append(dict(seed=q["seed"],arm=arm,round=r,step=j,early=early,last=last,lost=cost,
                         forcedSales=stage["cleanup"]["sold"]-stage["layout"]["sold"]))
    return rows


def report(root):
    require(digest(root/"verified.json")==DATA and digest(root/"end-review.json")==PREVIOUS,
            "Unexpected training dataset")
    source = read(root/"verified.json")
    require(source["split"]=="train" and not source["independent"],"Training only")
    rows = []
    for row in source["rows"]:
        q = row["q"]
        require(133910000<=q["seed"]<133910300,"Wrong seed")
        for arm in ("safe-refresh","safe-buy"):
            if row["protection"][arm]["changed"]:
                rows.extend(review_arm(root/arm/str(q["seed"]),q,arm,shield.families()))
    def key(row):
        return tuple(row[k] for k in ("seed","arm","round","step"))
    previous = read(root/"end-review.json")
    require(len(rows)==len({key(r) for r in rows})==previous["counts"]["rounds"] and
            {key(r):r["lost"] for r in rows if r["last"] or r["lost"]}==
            {key(r):r["lost"] for r in previous["rows"]},"End review drift")
    checks = {
        "anyGrant":lambda r:r["early"],
        "item25":lambda r:any(a["item"]==25 for a in r["early"]),
        "item25Mon3tr":lambda r:any(a["item"]==25 and any(u["code"] in (235,236) for u in a["cores"])
                                      for a in r["early"]),
        "End":lambda r:r["last"],
        "lowTierEnd":lambda r:r["last"] and options(r["last"]["sales"],r["last"]["need"],strict=True),
        "relaxedEnd":lambda r:r["last"] and options(r["last"]["sales"],r["last"]["need"],strict=False)}
    totals = {}
    for name,pred in checks.items():
        flagged = [r for r in rows if pred(r)]
        totals[name] = dict(flagged=len(flagged),loss=sum(bool(r["lost"]) for r in flagged))
    return dict(verified=DATA,endReview=PREVIOUS,trainingOnly=True,deviceInputs=0,rounds=len(rows),
                counts=totals,rows=[r for r in rows if r["last"] or r["early"] or r["lost"]])


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("out",type=Path)
    cli.add_argument("--save",action="store_true")
    args = cli.parse_args()
    result = report(args.root.resolve())
    print(result["counts"])
    expansion.seal(args.out,result,"launch" if args.save else "verify")
