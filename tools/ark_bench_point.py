"""The first eligible sale of a deployed last copy with an actual same-card Bench option."""
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_reoffer_point import mark, shelf, proposal, require, clean, source, _inputs, _amount

FEATURES = ("round","life","gold","room","level","field","cap","price","gear","linked","elite",
            "age","front","familyCount","hand","handElite","handCore","handTier","handGear",
            "rack","shelfMerge","affordable","unlocked","freeRefresh","alreadySold","stepInRound",
            "benchGap","endGap")


def select(step,data,cores):
    top = proposal(data)
    ti,tf,kinds,ptr,ids,logits,items,pin = data
    rnd = ti[0][3]
    if not (7<=rnd<=14 and clean(data) and kinds[top]==2 and ids[top] in cores):
        return None
    t,f = source(data,top,2)
    units = [(u,v) for u,v in zip(ti,tf,strict=True) if u[0]==1]
    if t[11]!=1 or sum(u[1] in cores[t[1]] for u,_ in units)!=1:
        return None
    choices = [j for j,k in enumerate(kinds) if k==7 and ptr[j]==ptr[top]]
    if not choices:
        return None
    bench, = choices
    g = tf[0]
    room,cap = _amount(g[9],10),_amount(g[10],10)
    field = sum(u[11]==1 for u,_ in units)
    require(ids[bench]==ids[top] and not items[bench] and 0<room<=10 and 0<field<=cap<=12
            and kinds.count(0)==1,"Impossible withdrawal")
    hand = [(u,v) for u,v in units if u[11]==2]
    cash,price = _amount(g[1],20),_amount(f[8],6)
    costs = [_amount(v[2],5) for u,v in zip(ti,tf) if u[0]==2 and u[1] and v[0]==1 and not v[5]]
    x = [rnd,_amount(g[2],40),cash,room,_amount(g[3],6),field,cap,price,sum(map(bool,t[2:5])),
         int(bool(f[17] or f[18])),int(bool(f[0])),_amount(f[6],14),int(1<=t[5]<=9),
         len({cores[u[1]][0] for u,_ in units if u[1] in cores}),len(hand),
         sum(bool(v[0]) for u,v in hand),sum(u[1] in cores for u,v in hand),
         max((_amount(v[1],6) for u,v in hand),default=0),sum(any(u[2:5]) for u,v in hand),
         sum(u[0]==4 and u[11]==3 for u in ti),len(shelf(data)),sum(k<=cash for k in costs),
         sum(cash<k<=cash+price for k in costs),_amount(g[5],3),_amount(g[8],3),_amount(g[15],40),
         logits[top]-logits[bench],logits[top]-logits[kinds.index(0)]]
    require(len(x)==len(FEATURES) and room+len(hand)<=10 and price>0,"Bad inventory")
    return dict(**mark(step,data,bench),code=t[1],x=x,pin=pin)


def first(folder,cores):
    """Scan the controlled seat's own proposals, never outcomes or future actions."""
    lengths,kinds,codes,scores = [(folder/f).read_bytes() for f in ("kc.i32","ct.u8","cA.u16","lg.f32")]
    offset,previous = 0,-1
    for step,(rnd,) in enumerate(struct.iter_unpack("<h",(folder/"round.i16").read_bytes())):
        if rnd<previous or rnd>14:
            break
        previous = rnd
        size, = struct.unpack_from("<i",lengths,4*step)
        require(0<size<=65535,"Bad legal list")
        if rnd>=7 and 7 in kinds[offset:offset+size]:
            logits = struct.unpack_from(f"<{size}f",scores,4*offset)
            top = offset+max(range(size),key=logits.__getitem__)
            if kinds[top]==2 and struct.unpack_from("<H",codes,2*top)[0] in cores:
                q = select(step,_inputs(folder,step),cores)
                if q:
                    return q
        offset += size
    return None
