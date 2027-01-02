"""First same-round decision after a sale with a visible, affordable immediate merge.

Selection uses only the previous proposal and the current observation. Both
rollouts keep the first sale. No outcome, later offer or eventual UID is a feature.
"""
from math import isfinite
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_trade_targets import _inputs, _amount, require

BUY, SELL = 1, 2
FEATURES = ("round","life","gold","room","level","field","cap","salePrice","saleBoard","saleCore",
            "cashNeeded","roomNeeded","mergeCost","tier","copies","onBoard","equipped","medic","isCore",
            "otherBuy","sellAgain","sellCore","upgrade","gap")


def proposal(tensors):
    ti,tf,kinds,ptr,ids,logits,items,_ = tensors
    require(len(ti)==len(tf) and ti and ti[0][0]==0 and kinds
            and len(kinds)==len(ptr)==len(ids)==len(logits)==len(items)
            and all(map(isfinite,logits)) and all(isfinite(x) for row in tf for x in row),
            "Corrupt economics inputs")
    return max(range(len(kinds)),key=logits.__getitem__)


def source(tensors, j, kind):
    ti,tf,kinds,ptr,ids,_,items,_ = tensors
    p,b = ptr[j]
    require(kinds[j]==kind and b==-1 and 0<p<len(ti) and ti[p][:2]==(3-kind,ids[j])
            and (items[j]==ti[p][2] if kind==BUY else not items[j]),"Bad candidate binding")
    return ti[p],tf[p]


def clean(tensors):
    ti,tf = tensors[:2]
    return (ti[0][4]==1 and not tf[0][17] and not tf[0][26] and
            not any(t[0]==1 and t[11] not in (1,2) for t in ti)
            and sum(t[0]==4 and t[11]==3 for t in ti)<=5)


def select(step, before, now, cores):
    prev,top = proposal(before),proposal(now)
    ti,tf,kinds,ptr,ids,logits,_,pin = now
    rnd = ti[0][3]
    if not (1<=rnd<=14 and before[0][0][3]==rnd and clean(before) and clean(now)
            and before[2][prev]==SELL and kinds[top] in (0,1,2,3,4)):
        return None
    sold,price = source(before,prev,SELL)
    if kinds[top]==BUY and source(now,top,BUY)[1][10]:
        return None
    old,g = before[1][0],tf[0]
    cash,room = _amount(g[1],20),_amount(g[9],10)
    proceeds = _amount(price[8],6)
    prior = _amount(old[1],20)
    if not room or cash-prior!=proceeds or not proceeds:
        return None
    choices = []
    for i,k in enumerate(kinds):
        if k!=BUY or not ids[i]:
            continue
        t,f = source(now,i,BUY)
        if f[10]!=1 or f[8] or t[1]==sold[1]:
            continue
        slot,cost = t[5]-1,_amount(f[2],5)
        require(0<=slot<8 and sum(s[0]==2 and s[5]==slot+1 for s in ti)==1 and
                sum(p==ptr[i] for j,p in enumerate(ptr) if kinds[j]==BUY)==1
                and not t[2] and f[0]==f[3]==f[14]==1 and not any(f[x] for x in (1,5,15))
                and cost<=cash, "Unbuyable merge")
        earlier = [(s,z) for s,z in zip(before[0],before[1]) if s[0]==2 and s[5]==slot+1]
        if len(earlier)!=1 or earlier[0][0]!=t or not cost:
            continue
        z = earlier[0][1]
        if (z[0]!=1 or z[5] or z[15] or z[10]!=1 or _amount(z[2],5)!=cost):
            continue
        choices.append((i,slot,cost,f))
    if not choices:
        return None
    j,slot,cost,f = max(choices,key=lambda c:logits[c[0]])
    copies = [t for t in ti if t[:2]==(1,ids[j])]
    field = sum(t[0]==1 and t[11]==1 for t in ti)
    if not field:
        return None
    require(0<len(copies)==_amount(f[7],2) and room<=10, "Unbound merge ingredients")
    x = [rnd,_amount(g[2],40),cash,room,_amount(g[3],6),field,_amount(g[10],10),
         proceeds,int(sold[11]==1),int(sold[1] in cores),int(cost>prior),int(not old[9]),
         cost,_amount(f[6],6),len(copies),sum(t[11]==1 for t in copies),
         sum(bool(any(t[2:5])) for t in copies),int(f[9]),int(ids[j] in cores),
         int(kinds[top]==BUY),int(kinds[top]==SELL),int(kinds[top]==SELL and ids[top] in cores),
         int(kinds[top]==4),logits[top]-logits[j]]
    require(len(x)==len(FEATURES),"Feature drift")
    return dict(round=rnd,step=step,expected=top,alternative=j,count=len(kinds),kind=kinds[top],
                slot=slot,code=ids[j],sold=sold[1],price=cost,prior=before[-1],pin=pin,x=x)


def first(folder,cores):
    names = ("round.i16","kc.i32","ct.u8","lg.f32","tn.u8","cp.i16","tf.f16")
    rounds,sizes,actions,scores,counts,pointers,floats = [(folder/n).read_bytes() for n in names]
    prev = offset = start = 0
    sale = False
    for step,(rnd,) in enumerate(struct.iter_unpack("<h",rounds)):
        if rnd<prev or rnd>14:
            break
        count, = struct.unpack_from("<i",sizes,4*step)
        require(0<count<=65535 and counts[step]>0,"Corrupt offsets")
        logits = struct.unpack_from(f"<{count}f",scores,4*offset)
        kind = actions[offset+max(range(count),key=logits.__getitem__)]
        if sale and rnd==prev and kind<=4:
            for i in range(offset,offset+count):
                if actions[i]!=BUY:
                    continue
                p, = struct.unpack_from("<h",pointers,4*i)
                require(0<p<counts[step],"Missing shop pointer")
                if struct.unpack_from("<e",floats,64*(start+p)+20)[0]==1:
                    pick = select(step,_inputs(folder,step-1),_inputs(folder,step),cores)
                    if pick is not None:
                        return pick
                    break
        prev,sale = rnd,kind==SELL
        offset += count
        start += counts[step]
    return None
