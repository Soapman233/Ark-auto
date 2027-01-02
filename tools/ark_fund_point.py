"""Bound the cash shortfall to distinct legal, unlinked, unequipped one-gold hand sales."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_level_point as level
from ark_level_point import require, _inputs, _amount, source, proposal

# V3_1_1 sale triggers. Includes the paired elite forms for validation.
SPECIAL = (29,30,65,66,121,122,123,124)
FEATURES = (*level.FEATURES,"safe","singles","soldTier","soldPairs","soldAge","soldGap","topBoard",
            "topLinked","topCore","otherGear","spareRack","frontCount")


def options(data,code,cores):
    ti,tf,kinds,ptr,ids,scores,_,_ = data
    positions = set()
    ranked = []
    for j,kind in enumerate(kinds):
        if kind!=2 or ids[j]==code or ids[j] in cores or ids[j] in SPECIAL:
            continue
        t,f = source(data,j,2)
        if (t[11]!=2 or any(t[2:5]) or _amount(f[8],6)!=1 or any(f[n] for n in (0,4,5,10,17,18))):
            continue
        pos = ptr[j][0]
        require(pos not in positions and f[2] in (.5,1.),"Duplicate or unbound funding option")
        positions.add(pos)
        ranked.append(j)
    return sorted(ranked,key=lambda j:(tf[ptr[j][0]][2]!=.5,-scores[j]))


def select(q,data,cores):
    """Only the observation available before upgrading may enter the predictor."""
    pick = level.select(q["step"],data,cores)
    require(pick is not None and all(q[k]==v for k,v in pick.items()),"Unbound opening")
    ti,tf,kinds,ptr,ids,scores,_,_ = data
    gap = q["x"][8]
    ranked = options(data,q["code"],cores)
    if len(ranked)<gap:
        return None
    sells = [j for j,k in enumerate(kinds) if k==2]
    j = max(sells,key=scores.__getitem__)
    t,f = source(data,j,2)
    choices = [tf[ptr[k][0]] for k in ranked]
    planned = choices[:gap]
    units = [(t,v) for t,v in zip(ti,tf) if t[0]==1]
    x = [*q["x"],len(ranked),sum(v[2]==.5 for v in choices),
         sum(_amount(v[1],6) for v in planned),sum(v[2]>.5 for v in planned),
         sum(_amount(v[6],14) for v in planned),scores[j]-scores[ranked[0]],int(t[11]==1),
         int(bool(f[17] or f[18])),int(ids[j] in cores),sum(bool(v[5]) for t,v in units),
         5-q["x"][22]-q["x"][12],sum(t[11]==1 and t[5] and t[5]<=9 for t,v in units)]
    require(1<=gap<=3 and len(x)==len(FEATURES),"Bad plan")
    return dict(x=x,options=ranked,gap=gap)


def step(q,data,i,cores):
    ti,tf,kinds,ptr,ids,scores,_,_ = data
    g = tf[0]
    proposal(data)
    gap = q["x"][8]
    gold = _amount(g[1],20)
    require(0<=i<=gap+1 and ti[0][3:5]==(q["round"],1) and not g[17] and not g[26]
            and _amount(g[3],6)==(5 if i else 4) and _amount(g[9],10)>0,"Wrong step or level")
    pos, = [j for j,t in enumerate(ti) if t[0]==2 and t[5]==q["slot"]+1]
    f = tf[pos]
    require(ti[pos][1]==q["code"] and _amount(f[2],5)==q["price"] and f[10]==f[0]==1
            and not f[5] and not f[8],"Offer lost")
    eligible = options(data,q["code"],cores)
    if i==0:
        require(gold+gap==_amount(g[4],15)+q["price"] and len(eligible)>=gap,"Not fundable")
        chosen, = [j for j,k in enumerate(kinds) if k==4]
    else:
        require(gold+gap==q["price"]+i-1,"Balance drift")
        if i<=gap:
            require(len(eligible)>=gap-i+1,"No safe hand slot")
            chosen = eligible[0]
        else:
            chosen, = [j for j,k in enumerate(kinds) if k==1 and ids[j]==q["code"]
                       and source(data,j,1)[0][5]==q["slot"]+1]
    return chosen,len(eligible)
