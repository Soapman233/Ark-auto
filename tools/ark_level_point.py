"""Identify the first level-four tradeoff using only the decision-time observation."""
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_merge_point import proposal, clean, source, _amount, _inputs, require, BUY

LEVEL = 4
FEATURES = ("round","life","cash","room","deployed","cap","upgradePrice","price","shortfall",
            "tier","copies","fieldCopies","gear","medic","core","otherPairs","otherMerges",
            "freeRefreshes","refreshes","alreadySold","stepInRound","rosterCores","rack","advantage")


def select(step, data, cores):
    top = proposal(data)
    ti,tf,kinds,ptr,ids,logits,items,pin = data
    rnd,g = ti[0][3],tf[0]
    if (kinds[top] not in (BUY,LEVEL) or LEVEL not in kinds or not 1<=rnd<=14
            or not clean(data) or _amount(g[3],6)!=4):
        return None
    lev = kinds.index(LEVEL)
    cash,cost,room = _amount(g[1],20),_amount(g[4],15),_amount(g[9],10)
    require(kinds.count(LEVEL)==1 and not ids[lev] and not items[lev] and ptr[lev]==(-1,-1)
            and 0<=cost<=cash and g[13]==g[27]==1,"Unbound shop upgrade")
    if not room or not cost:
        return None
    merges,slots = [],set()
    for j,k in enumerate(kinds):
        if k!=BUY or not ids[j]:
            continue
        t,f = source(data,j,BUY)
        slot,price = t[5]-1,_amount(f[2],5)
        require(0<=slot<8 and slot not in slots and sum(s[0]==2 and s[5]==slot+1 for s in ti)==1
                and f[0]==f[3]==f[14]==1 and not any(f[n] for n in (1,5,15)) and not t[2]
                and price<=cash,"Unbound shelf card")
        slots.add(slot)
        if f[10]==1 and not f[8] and price>0 and cost+price>cash:
            merges.append((j,slot,price,f))
    if not merges:
        return None
    buy,slot,price,f = max(merges,key=lambda r:logits[r[0]])
    if top not in (lev,buy):
        return None
    code = ids[buy]
    units = [t for t in ti if t[0]==1]
    ingredients = [t for t in units if t[1]==code]
    deployed,cap = sum(t[11]==1 for t in units),_amount(g[10],10)
    if not deployed:
        return None
    require(0<len(ingredients)==_amount(f[7],2)<=2 and deployed<=cap<=12 and room<=10,
            "Mismatched merge inputs")
    gear = sum(bool(i) for t in ingredients for i in t[2:5])
    rack = sum(t[0]==4 and t[11]==3 for t in ti)
    shelf = [z for t,z in zip(ti,tf) if t[0]==2 and t[1] and not z[5] and t[1]!=code]
    x = [rnd,_amount(g[2],40),cash,room,deployed,cap,cost,price,cost+price-cash,
         _amount(f[6],6),len(ingredients),sum(t[11]==1 for t in ingredients),gear,
         int(f[9]),int(code in cores),sum(z[7]==.5 for z in shelf),sum(z[10]==1 for z in shelf),
         _amount(g[5],3),_amount(g[6],16),_amount(g[8],3),_amount(g[15],40),
         sum(t[1] in cores for t in units),rack,logits[lev]-logits[buy]]
    require(len(x)==len(FEATURES),"Wrong feature vector")
    return dict(round=rnd,step=step,count=len(kinds),expected=top,alternative=buy if top==lev else lev,
                base="level" if top==lev else "merge",slot=slot,code=code,price=price,levelPrice=cost,
                risk=gear+rack>5,pin=pin,x=x)


def first(folder,cores):
    """Read no action or settlement file. Stop before the next seat."""
    files = ("round.i16","kc.i32","ct.u8","lg.f32","tn.u8","tf.f16")
    rounds,sizes,types,scores,counts,floats = [(folder/name).read_bytes() for name in files]
    offset = start = previous = 0
    for step,(rnd,) in enumerate(struct.iter_unpack("<h",rounds)):
        if rnd<previous or rnd>14:
            break
        count, = struct.unpack_from("<i",sizes,4*step)
        require(0<count<=65535 and counts[step]>0,"Bad decision span")
        kinds = types[offset:offset+count]
        if LEVEL in kinds and BUY in kinds and _amount(struct.unpack_from("<e",floats,start*64+6)[0],6)==4:
            scores_at = struct.unpack_from(f"<{count}f",scores,offset*4)
            if kinds[max(range(count),key=scores_at.__getitem__)] in (BUY,LEVEL):
                pick = select(step,_inputs(folder,step),cores)
                if pick:
                    return pick
        previous = rnd
        offset += count
        start += counts[step]
    return None
