"""First low-life preparation fork, selected without future actions or settlement."""
from itertools import accumulate
from math import isfinite
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_early_point import audit, branch, collect, digest, expansion, pairs, points, read, require, _amount, _inputs

KINDS = {0:"end",1:"buy",4:"level"}


def observe(folder,step):
    ti,tf,kinds,ptr,ids,scores,items,fp = _inputs(folder,step)
    rnd,phase = ti[0][3:5]
    require(8<=rnd<=13 and ti[0][0]==0 and phase==1 and all(map(isfinite,scores))
            and kinds.count(0)==kinds.count(3)==1 and kinds.count(4)<=1,"Invalid phase")
    top = max(range(len(kinds)),key=scores.__getitem__)
    g = tf[0]
    life,gold,room = _amount(g[2],40),_amount(g[1],20),_amount(g[9],10)
    require(kinds[top]==3 and 0<life<=10 and 0<=room<=10 and not g[17] and not g[26],"Wrong fork")
    up,level = _amount(g[4],15),_amount(g[3],6)
    choices = []
    for i,t in enumerate(kinds):
        if t not in KINDS or t==1 and not ids[i]:
            continue
        c = dict(index=i,kind=KINDS[t],slot=None,code=None,price=up if t==4 else 0,
                 tier=0,normal=0,elite=False,merge=False,medic=False)
        if t==1:
            p,other = ptr[i]
            require(not items[i] and 0<p<len(ti) and other==-1 and ti[p][:3]==(2,ids[i],0),
                    "Unbound operator")
            slot = ti[p][5]-1
            f = tf[p]
            require(f[0]==f[3]==f[14]==1 and f[1]==f[5]==f[15]==0 and 0<=slot<8
                    and all(f[k] in (0,1) for k in (8,9,10))
                    and sum(x[0]==2 and x[5]==slot+1 for x in ti)==1,"Invalid offer")
            c.update(slot=slot,code=ids[i],price=_amount(f[2],5),tier=_amount(f[6],6),
                     normal=_amount(f[7],2),elite=bool(f[8]),medic=bool(f[9]),merge=bool(f[10]))
        require(0<=c["price"]<=gold,"Unaffordable choice")
        choices.append(c)
    require(len({c["slot"] for c in choices if c["kind"]=="buy"})==sum(c["kind"]=="buy" for c in choices),
            "Duplicate shop slot")
    return dict(step=step,round=rnd,expected=top,count=len(kinds),life=life,gold=gold,room=room,
                level=level,upgrade=up,free=_amount(g[5],3),healers=_amount(g[11],3),
                units=sum(x[0]==1 and x[11]==1 for x in ti),capacity=_amount(g[10],10),
                choices=choices,fingerprint=fp)


def first(folder):
    rounds = [v for v, in struct.iter_unpack("<h",(folder/"round.i16").read_bytes())]
    stop = next(i for i,(r,s) in enumerate(zip(rounds,rounds[1:]),1) if s<r or s>=14)
    off = list(accumulate((v for v, in struct.iter_unpack("<i",(folder/"kc.i32").read_bytes())),initial=0))
    tok = list(accumulate((folder/"tn.u8").read_bytes(),initial=0))
    def prefix(path,n):
        with (folder/path).open("rb") as f:
            data = f.read(n)
        require(len(data)==n,"Short observation")
        return data
    tf = prefix("tf.f16",64*tok[stop])
    ct = prefix("ct.u8",off[stop])
    lg = prefix("lg.f32",4*off[stop])
    for step,r in enumerate(rounds[:stop]):
        lo,hi = off[step:step+2]
        types = ct[lo:hi]
        if not 8<=r<=13 or not {0,3}<=set(types):
            continue
        g = struct.unpack_from("<32e",tf,tok[step]*64)
        if g[17] or g[26] or not 0<_amount(g[2],40)<=10:
            continue
        values = struct.unpack_from(f"<{hi-lo}f",lg,lo*4)
        require(all(map(isfinite,values)),"Non-finite scores")
        if types[max(range(len(types)),key=values.__getitem__)]==3:
            return observe(folder,step)
    return None


def receipt(q,c):
    require(c in q["choices"] and type(c["index"]) is int and
            0<=c["index"]<q["count"] and c["index"]!=q["expected"],"Not a bound alternative")
    mark = {k:q[k] for k in ("step","round","expected","count")}
    action = dict(kind=c["kind"])
    if c["kind"]=="buy":
        action.update(idx=c["slot"])
    kind = next(k for k,name in KINDS.items() if name==c["kind"])
    return dict(seed=q["seed"],plan=dict(mark,alternative=c["index"]),actions=[3,kind],
                original=dict(kind="refresh"),changed=action)


def schedule(source,prior,root,split):
    require(split in ("train","development"),"Invalid split")
    sets = [(prior/split,collect.freeze(source,split))]
    if split=="train":
        sets.append((root/"extra/refresh",expansion.freeze(source)))
    engine = points.build(verify=True)
    tasks,folders = [],{}
    for src,plan in sets:
        base = src.parent if src.name=="refresh" else src
        audit.match(read(base/"frozen.json"),plan,"Changed control set")
        for g in plan["groups"]:
            s = g["seed"]
            require(s not in folders,"Repeated opening")
            folder = folders[s] = src/str(s)
            audit.match(read(folder/"plan.json"),collect.invocation(engine,folder,plan,g),"Wrong baseline")
            q = first(folder)
            if q:
                tasks.append(dict(**g,**q))
    require(len(folders)==(900 if split=="train" else 200),"Missing openings")
    return tasks,folders
