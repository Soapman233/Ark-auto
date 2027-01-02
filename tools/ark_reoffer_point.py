"""Protect a specific last copy, then reconsider only a sale of that same card."""
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_fund_point as hand
from ark_merge_point import proposal, source, clean, require, _inputs, _amount

FEATURES = ("round","life","gold","room","level","deployed","cap","board","gear","linked",
            "coreTier","coreAge","coreFamilies","otherTier","otherAge","otherCopies","alternatives",
            "singles","merges","canUpgrade","saleGap","endGap")
LATER = ("delay","newGold","newRoom","newDeployed","newMerges","newBoard","newGear","newEndGap")


def mark(step,data,alt):
    return dict(step=step,round=data[0][0][3],count=len(data[2]),expected=proposal(data),alternative=alt)


def last(data,cores):
    top = proposal(data)
    ti,tf,kinds,ptr,ids,_,_,_ = data
    if (not 1<=ti[0][3]<=14 or kinds[top]!=2 or ids[top] not in cores
            or not clean(data) or kinds.count(0)!=1):
        return False
    t,f = source(data,top,2)
    return (_amount(f[8],6)==1 and sum(u[0]==1 and u[1] in cores[t[1]] for u in ti)==1)


def shelf(data):
    return {t[1] for t,f in zip(data[0],data[1]) if t[0]==2 and t[1] and f[10]==1 and not f[5]}


def select(step,data,cores):
    if not last(data,cores):
        return None
    ti,tf,kinds,ptr,ids,scores,_,pin = data
    top = proposal(data)
    t,f = source(data,top,2)
    merges = shelf(data)
    candidates = [j for j in hand.options(data,0,cores) if ids[j] not in merges]
    if not candidates:
        return None
    alt,g = candidates[0],tf[0]
    other,h = source(data,alt,2)
    roster = [u for u in ti if u[0]==1]
    x = [ti[0][3],_amount(g[2],40),_amount(g[1],20),_amount(g[9],10),_amount(g[3],6),
         sum(u[11]==1 for u in roster),_amount(g[10],10),int(t[11]==1),sum(map(bool,t[2:5])),
         int(bool(f[17] or f[18])),_amount(f[1],6),_amount(f[6],14),
         len({cores[u[1]][0] for u in roster if u[1] in cores}),_amount(h[1],6),_amount(h[6],14),
         _amount(h[2],2),len(candidates),sum(tf[ptr[j][0]][2]==.5 for j in candidates),
         len(merges),int(4 in kinds),scores[top]-scores[alt],scores[top]-scores[kinds.index(0)]]
    require(len(x)==len(FEATURES) and 0<=x[5]<=x[6] and x[3]<=10,"Invalid initial state")
    return dict(first=mark(step,data,alt),round=x[0],code=t[1],other=other[1],x=x,pin=pin)


def first(folder,cores):
    """Read only the first seat. Never use later cards, teammate outcomes or IDs as features."""
    def values(name):
        return (folder/name).read_bytes()
    sizes = values("kc.i32")
    scores,types,ids = values("lg.f32"),values("ct.u8"),values("cA.u16")
    offset,previous = 0,-1
    for i,(rnd,) in enumerate(struct.iter_unpack("<h",values("round.i16"))):
        if rnd<previous or rnd>14:
            break
        previous = rnd
        n, = struct.unpack_from("<i",sizes,4*i)
        require(0<n<=65535,"Unknown candidate count")
        logits = struct.unpack_from(f"<{n}f",scores,4*offset)
        top = offset+max(range(n),key=logits.__getitem__)
        if types[top]==2 and struct.unpack_from("<H",ids,2*top)[0] in cores:
            q = select(i,_inputs(folder,i),cores)
            if q:
                return q
        offset += n
    return None


def follow(folder,q,ops,uid,cores):
    """Stop scanning at the first proposal to sell the same UID, even if ineligible."""
    start = q["first"]["step"]
    for step,(before,_) in ops.items():
        if step<=start:
            continue
        if before["round"]!=q["round"]:
            break
        if json.loads(before["act"])!=dict(kind="sell",uid=uid):
            continue
        data = _inputs(folder,step)
        if not last(data,cores):
            break
        ti,tf,kinds,ptr,ids,scores,items,pin = data
        top,end = proposal(data),kinds.index(0)
        t,_ = source(data,top,2)
        require(t[1]==q["code"] and ti[0][3]==q["round"] and not ids[end] and not items[end]
                and ptr[end]==(-1,-1),"Unbound same-card offer")
        y = [step-start,_amount(tf[0][1],20),_amount(tf[0][9],10),sum(u[0]==1 and u[11]==1 for u in ti),
             len(shelf(data)),int(t[11]==1),sum(map(bool,t[2:5])),scores[top]-scores[end]]
        require(len(y)==len(LATER),"Invalid follow-up")
        return dict(second=mark(step,data,end),y=y,pin=pin)
    return None
