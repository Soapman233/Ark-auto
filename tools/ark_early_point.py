"""Choose an early court economy decision from a pre-action observation only."""
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_buy_expand as expansion
from ark_buy_expand import audit, branch, collect, digest, pairs, points, read, require
from ark_trade_targets import _inputs, _amount
from ark_hidden_features import _rows

ROUNDS = (10,11)
ARMS = ("refresh","buy","visible","end")


@lru_cache(maxsize=1)
def catalog():
    return points.catalog()


def shelf(offers):
    """Prioritize a missing core, then an immediate merge, then cheaper and leftmost."""
    require(offers and len(set(c["slot"] for c in offers))==len(offers),"Ambiguous core shelf")
    for c in offers:
        require(all(type(c[k]) is int and c[k]>=0 for k in ("slot","price","owned","index"))
                and c["slot"]<8 and type(c["merge"]) is bool,"Bad core offer")
    return min(offers,key=lambda c:(c["owned"]>0,not c["merge"],c["price"],c["slot"]))["index"]


def observe(folder,step,rnd):
    book = catalog()
    ti,tf,types,ptr,ids,scores,items,fp = _inputs(folder,step)
    require(rnd in ROUNDS and ti[0][0]==0 and ti[0][3:5]==(rnd,1),"Wrong observation")
    original,buy,end = points.choose(types,ids,scores,book)
    g = tf[0]
    gold,room = _amount(g[1],20),_amount(g[9],10)
    require(0<room<=10,"No free hand slot")
    have = [book[t[1]] for t in ti if t[0]==1 and t[1] in book]
    offers = []
    for i,kind in enumerate(types):
        if kind!=1 or ids[i] not in book:
            continue
        p,other = ptr[i]
        require(0<p<len(ti) and other==-1 and items[i]==0 and ti[p][:3]==(2,ids[i],0),"Bad buy pointer")
        t,f = ti[p],tf[p]
        price = _amount(f[2],5)
        require(sum(u[0]==2 and u[5]==t[5] for u in ti)==1 and price<=gold and
                f[0]==f[3]==f[14]==1 and f[1]==f[5]==f[15]==0 and f[10] in (0,1),"Bad shop")
        name = book[ids[i]]
        copies = have.count(name)
        require(_amount(f[7],2)+int(f[8])<=copies and f[8] in (0,1)
                and (copies>0)==bool(f[7] or f[8]),"Bad core count")
        offers.append(dict(index=i,slot=t[5]-1,code=ids[i],name=name,price=price,owned=copies,
                           merge=bool(f[10]),tier=_amount(f[6],6),elite=bool(f[8])))
    return dict(step=step,round=rnd,count=len(types),expected=original,alternative=buy,
                visible=shelf(offers),end=end,offers=offers,gold=gold,room=room,distinct=len(set(have)),
                life=_amount(g[2],40),level=_amount(g[3],6),free=_amount(g[5],3),
                pending=bool(g[17] or g[26]),fingerprint=fp)


def first(folder):
    # Only the first seat, before the R12 boundary. Actions and settlements are not inputs.
    k = last = 0
    ct = (folder/"ct.u8").read_bytes()
    rounds = struct.iter_unpack("<h",(folder/"round.i16").read_bytes())
    sizes = struct.iter_unpack("<i",(folder/"kc.i32").read_bytes())
    book = catalog()
    for j,((rnd,),(n,)) in enumerate(zip(rounds,sizes,strict=True)):
        if rnd<last or rnd>max(ROUNDS):
            return None
        last = rnd
        types = ct[k:k+n]
        require(0<n<=65535 and len(types)==n,"Incomplete candidate set")
        if rnd in ROUNDS and {0,1,3}<=set(types):
            ids = [v for v, in _rows(folder,"cA.u16","H",k,n)]
            if any(t==1 and c in book for t,c in zip(types,ids)):
                scores = [v for v, in _rows(folder,"lg.f32","f",k,n)]
                if points.choose(types,ids,scores,book):
                    return observe(folder,j,rnd)
        k += n
    raise ValueError("Missing seat boundary")


def offer(q,i):
    rows = [c for c in q["offers"] if c["index"]==i]
    require(len(rows)==1,"Not a unique buy")
    return rows[0]


def pick(q,arm):
    require(arm in ARMS,"Unknown arm")
    return q[dict(refresh="expected",buy="alternative",visible="visible",end="end")[arm]]


def label(row,index):
    require(index in {pick(row,a) for a in ARMS[1:]} and index!=row["expected"] and
            row["round"] in ROUNDS and type(index) is int and 0<=index<row["count"],"Illegal change")
    mark = dict(step=row["step"],round=row["round"],count=row["count"],
                expected=row["expected"],alternative=index)
    end = index==row["end"]
    chosen = dict(kind="end") if end else dict(kind="buy",idx=offer(row,index)["slot"])
    return dict(seed=row["seed"],plan=mark,actions=[3,0 if end else 1],original=dict(kind="refresh"),changed=chosen)


def key(tasks):
    rows = [dict(seed=q["seed"],**label(q,q["alternative"])["plan"]) for q in tasks]
    return sha256(json.dumps(rows,separators=(",",":")).encode()).hexdigest()


def plans(source,prior,root,split):
    require(split in ("train","development"),"Unknown partition")
    sets = [(prior/split,collect.freeze(source,split))]
    if split=="train":
        sets.append((root/"extra"/"refresh",expansion.freeze(source)))
    engine = points.build(verify=True)
    tasks,folders = [],{}
    for src,frozen in sets:
        header = src if src.name!="refresh" else src.parent
        audit.match(read(header/"frozen.json"),frozen,"Different control population")
        for g in frozen["groups"]:
            s = g["seed"]
            require(s not in folders,"Repeated opening")
            folder = folders[s] = src/str(s)
            audit.match(read(folder/"plan.json"),collect.invocation(engine,folder,frozen,g),"Wrong baseline")
            row = first(folder)
            if row:
                tasks.append(dict(**g,**row))
    require(len(folders)==(900 if split=="train" else 200),"Bad partition size")
    return tasks,folders
