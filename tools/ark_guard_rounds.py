"""Three-stage ownership checks for sustained protection through automatic cleanup."""
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_buy_retain as retain
from ark_life_labels import board, catalog, require


def cleanup_added(phases,receipts,families,seq,grants):
    """Confirm a new elite using two inventories. Do not infer which event granted it."""
    layout,cleanup,end = (phases[k] for k in ("layout","cleanup","end"))
    more = cleanup.keys()-layout.keys()
    if not any(cleanup[uid][1]==1 for uid in more):
        return {}
    a,b,c = (receipts[k] for k in ("layout","cleanup","end"))
    require(len(more)==1 and cleanup==end and a["overflow"] and not b["overflow"] and
            a["room"]==0 and a["sold"]+1==b["sold"] and b["gold"]>a["gold"]
            and all(a[k]==b[k]==c[k] for k in ("step","seed","round"))
            and all(b[k]==c[k] for k in ("room","sold","gold","overflow","offers")),
            "Unverified cleanup transition")
    uid, = more
    code,zone = cleanup[uid]
    normal,elite = families[code]
    removed = [layout[u] for u in layout.keys()-cleanup.keys()]
    require(code==elite and zone==1 and uid not in phases["pre"] and uid==seq+2 and uid>max(layout)
            and all(layout[k]==cleanup[k] for k in layout.keys()&cleanup.keys())
            and len(removed)==3 and (normal,1) in removed and (normal,3) in removed and
            sum(z==2 and k in grants and k not in (normal,elite) for k,z in removed)==1
            and all(k not in (normal,elite) for u,(k,z) in cleanup.items() if u!=uid),
            "Unknown new operator at cleanup")
    return {uid:code}


def verify(dst,q,run,actions,finish,timings,changes,core_codes):
    codes,names,families = catalog()
    book = range(1,len(codes)+1)
    keys = {v:k for k,v in codes.items()}
    import ark_life_roster
    grants = {k for k,v in ark_life_roster.catalog().items() if "garrison_200_a" in v["garrisonIds"]}
    first = q["round"]
    game = run.games[0]
    require(list(finish)==list(range(1,len(game["real"]["lp"])+1)),"Incomplete receipts")
    observed = {}
    with (dst/"boards.jsonl").open(encoding="utf-8-sig") as stream:
        for line in stream:
            row = json.loads(line)
            st = row["q"]["st"]
            rnd = st["round"]
            if st["band"]!=board.BAND or not first<=rnd<=14:
                continue
            require(st["seed"]==q["seed"] and rnd not in observed and rnd in finish,"Wrong board")
            ids = [i for i in timings if actions[i][0]["round"]==rnd]
            require(ids and ids==list(range(ids[0],ids[-1]+1)),"Step gap")
            ops = [(json.loads(actions[i][1]["act"])["kind"],actions[i][1]["ok"]) for i in ids]
            stats = retain.termination(ops)
            applied = Counter(k for k,ok in ops if ok)
            us = row["q"]["us"]
            require(us["steps"]==len(ids) and us["sells"]==applied["sell"] and us["buys"]==applied["buy"]
                    and us["refreshes"]==applied["refresh"],"Changed counters")
            phases = {p:retain.inventory(rec,book) for p,rec in finish[rnd].items()}
            pieces = ([p for _,p in st["board"]],st["hand"],st["temp"])
            phases["pre"] = {p["u"]:(codes[p["id"]],z) for z,group in enumerate(pieces,1)
                             for p in group if p and p["k"]=="chess"}
            require(phases["pre"]==retain.inventory(actions[ids[-1]][1],book),"Changed pre-layout holdings")
            added = cleanup_added(phases,finish[rnd],families,st['uidSeq'],grants)
            if added:
                following = next((a for a,b in actions.values() if a["round"]==rnd+1),None)
                require(following is not None and retain.inventory(following,book)==phases["end"],
                        "Unconfirmed ownership after cleanup")
                require({u:k for u,(k,z) in phases["pre"].items()}==
                        {u:k for u,(k,z) in phases["layout"].items()},"Inventory changed before cleanup")
            _,court = board._frame(st,row["a"],game["real"],codes,names,
                                   acquired_at_cleanup={u:keys[k] for u,k in added.items()})
            placed = {v[0]:codes[v[4]] for v in row["a"]["board"] if v[3]=="chess"}
            require(placed=={u:k for u,(k,z) in phases["end"].items() if z==1},"Final UID mismatch")
            held = {p:sorted([u,k,z] for u,(k,z) in cards.items() if k in core_codes)
                    for p,cards in phases.items()}
            blocked = [e for e in changes if e["round"]==rnd]
            observed[rnd] = dict(reached=True,**stats,uid=held,owned=len(held["end"]),
                fielded=any(z==1 for _,_,z in held["end"]),cores=len(court),sales=us["sells"],
                blocked=len(blocked),decisionNs=sum(timings[i] for i in ids),
                guardNs=sum(e["ns"] for e in blocked),newAtCleanup=sorted(added.items()))
    require(list(observed)==[r for r in finish if first<=r<=14],"Missing reached board")
    return {str(r):observed.get(r,dict(reached=False)) for r in range(first,15)}
