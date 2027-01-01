"""First eligible refresh with a singleton court operator. No future state or low-HP filter."""
from itertools import accumulate
from math import isfinite
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_guard_collect as controls
import ark_life_labels as labels
import ark_life_value as policy
from ark_life_point import _amount, _inputs, audit, digest, expansion, read, require


def families():
    codes,court,book = labels.catalog()
    pairs = sorted({book[codes[name]] for name in court})
    require(len(pairs)==4 and len({c for pair in pairs for c in pair})==8,"Wrong court catalog")
    return pairs


def singles(units, cores):
    present = []
    for pair in cores:
        copies = [(code,zone) for code,zone in units if code in pair]
        if len(copies)==1 and copies[0][1] in (1,2):
            code,zone = copies[0]
            present.append(dict(base=pair[0],code=code,zone=zone))
    return present


def target(cards, scores):
    eligible = [c for c in cards if not (c["normal"] or c["merge"] or c["elite"] or
                c["code"] in policy.DIY)]
    return max(eligible,key=lambda c:(c["tier"],scores[c["index"]],-c["slot"]),default=None)


def observe(home,step,cores):
    ti,tf,kinds,ptr,ids,scores,items,fp = _inputs(home,step)
    rnd,phase = ti[0][3:5]
    top = max(range(len(kinds)),key=scores.__getitem__)
    g = tf[0]
    life,gold,room = _amount(g[2],40),_amount(g[1],20),_amount(g[9],10)
    require(8<=rnd<=13 and ti[0][0]==0 and phase==1 and all(map(isfinite,scores))
            and kinds.count(0)==kinds.count(3)==1 and kinds[top]==3 and life>0 and
            0<room<=10 and not g[17] and not g[26],"Wrong guard point")
    units = [(t[1],t[11]) for t in ti if t[0]==1]
    held = singles(units,cores)
    require(held and all(z in (1,2) for _,z in units),"Unexpected inventory")
    book = labels.catalog()[2]
    cards = []
    for i,t in enumerate(kinds):
        if t!=1 or not ids[i]:
            continue
        p,other = ptr[i]
        require(not items[i] and 0<p<len(ti) and other==-1 and ti[p][:3]==(2,ids[i],0),
                "Not an operator")
        slot = ti[p][5]-1
        f = tf[p]
        require(f[0]==f[3]==f[14]==1 and f[1]==f[5]==f[15]==0 and 0<=slot<8
                and all(f[k] in (0,1) for k in (8,9,10))
                and sum(x[0]==2 and x[5]==slot+1 for x in ti)==1,"Unbound offer")
        c = dict(index=i,kind="buy",code=ids[i],slot=slot,price=_amount(f[2],5),
                 tier=_amount(f[6],6),normal=_amount(f[7],2),elite=bool(f[8]),medic=bool(f[9]),
                 merge=bool(f[10]))
        require(c["price"]<=gold,"Unaffordable card")
        cards.append(c)
    require(len({c["slot"] for c in cards})==len(cards),"Repeated card slot")
    pick = target(cards,scores)
    if pick is None:
        return None
    code = pick["code"]
    require(book[code][0]==code and not any(k in book[code] for k,z in units),
            "Ambiguous purchase family")
    return dict(step=step,round=rnd,expected=top,count=len(kinds),life=life,gold=gold,room=room,
                level=_amount(g[3],6),upgrade=_amount(g[4],15),free=_amount(g[5],3),
                healers=_amount(g[11],3),units=sum(z==1 for _,z in units),capacity=_amount(g[10],10),
                choices=[pick],offers=len(cards),held=held,core=any(code in pair for pair in cores),
                fingerprint=fp)


def first(home):
    cores = families()
    rounds = [v for v, in struct.iter_unpack("<h",(home/"round.i16").read_bytes())]
    stop = next(i for i,(r,s) in enumerate(zip(rounds,rounds[1:]),1) if s<r or s>=14)
    off = list(accumulate((v for v, in struct.iter_unpack("<i",(home/"kc.i32").read_bytes())),initial=0))
    tok = list(accumulate((home/"tn.u8").read_bytes(),initial=0))
    def prefix(name,n):
        with (home/name).open("rb") as f:
            data = f.read(n)
        require(len(data)==n,"Short observation")
        return data
    tf = prefix("tf.f16",64*tok[stop])
    ti = prefix("ti.i16",24*tok[stop])
    ct = prefix("ct.u8",off[stop])
    lg = prefix("lg.f32",4*off[stop])
    for step,r in enumerate(rounds[:stop]):
        lo,hi = off[step:step+2]
        kinds = ct[lo:hi]
        if not 8<=r<=13 or not {0,1,3}<=set(kinds):
            continue
        g = struct.unpack_from("<32e",tf,tok[step]*64)
        if g[17] or g[26] or not g[9] or g[2]<=0:
            continue
        scores = struct.unpack_from(f"<{hi-lo}f",lg,lo*4)
        if kinds[max(range(len(kinds)),key=scores.__getitem__)]!=3:
            continue
        tokens = struct.iter_unpack("<12h",ti[tok[step]*24:tok[step+1]*24])
        if not singles([(t[1],t[11]) for t in tokens if t[0]==1],cores):
            continue
        q = observe(home,step,cores)
        if q:
            return q
    return None


def schedule(source,batch,split):
    plan,bad = controls.run(source,batch/split,split,"verify",4)
    require(not bad,"Control layout fallback requires review")
    rows = []
    for group in plan["groups"]:
        q = first(batch/split/str(group["seed"]))
        if q:
            rows.append(dict(**group,**q))
    return rows,plan["groups"]
