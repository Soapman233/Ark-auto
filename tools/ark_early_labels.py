"""Outcome labels after an audited early choice. These observations never enter a prediction."""
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_early_retain as replay
from ark_early_retain import audit, early, point, read, require, retain

ACTIONS = {"buy":1,"refresh":3,"end":0}


def frame_counts(first,frames,last):
    seq = list(range(first,min(14,last)+1))
    require(seq and sorted(frames)==seq,"Missing a reached preparation")
    final = frames.get(14)
    return dict(steps=frames[first]["steps"],sales=frames[first]["sales"],
                pressure=any(f["capped"] or f["aborted"] for f in frames.values()),
                through=sum(f["steps"] for f in frames.values()),
                field=True if any(f["fielded"] for f in frames.values()) else False if final else None,
                fieldNow=frames[first]["fielded"],cores=final["cores"] if final else None)


def protected(q,result):
    require(q["seed"]==result["seed"] and result["changes"] and
            retain.mark(result["changes"][0])==point.label(q,q["alternative"])["plan"],
            "Wrong protected choice")
    rows = result["rounds"]
    require(list(map(int,sorted(rows)))==list(range(q["round"],15)),"Missing protected round")
    frames = {int(k):v for k,v in rows.items() if v["reached"]}
    interventions = result["changes"][1:]
    require(sum(f["blocked"] for f in frames.values())==len(interventions),"Missing blocked sales")
    return dict(**result["team"],**frame_counts(q["round"],frames,max(frames)),
                lastSale=False if 14 in frames else None,blocks=len(interventions),
                saleRound=None,nonLastSales=len(result["otherSales"]))


def trace(folder,q,arm,team):
    """Audit selected economic actions after the fork, separately from cleanup and swaps."""
    import numpy as np
    codes,names,book = retain._book()
    code = point.offer(q,q["alternative"])["code"]
    family = book[code][1:]
    step,first = q["step"],q["round"]
    plan = read(folder/"plan.json")
    bands = plan["settings"]["ECON_COOP_BANDS"].split(",")
    change = None if arm=="refresh" else point.label(q,point.pick(q,arm))["plan"]
    run,_ = audit.trajectory(folder,[q["seed"]],bands,np,plan=change)
    retain._index(plan,run.games)
    g = run.games[0]
    require(early.branch.team(run.games,q["seed"])[1]==team and g["start"]==0 and
            run.round[step]==first and run.a[step]==point.pick(q,arm),"Bad outcome binding")
    n = g["n"]
    idx = run.koff[:n] + run.a[:n]
    types = run.ct[idx]
    require(types[step]==ACTIONS[arm],"Wrong action")
    ids = np.memmap(folder/"cA.u16","<u2",mode="r")
    ptr = np.memmap(folder/"cp.i16","<i2",mode="r").reshape((-1,2))

    def units(j):
        return run.ti[run.toff[j]:run.toff[j+1]]

    def counts(j):
        return Counter(int(t[1]) for t in units(j) if t[0]==1 and t[1] in family)

    before = counts(step)
    item = point.offer(q,q["alternative"])
    require(sum(before.values())==item["owned"],"Changed initial inventory")
    if arm=="buy":
        p,other = ptr[idx[step]]
        require(0<p<len(units(step)) and other==-1 and ids[idx[step]]==code and
                tuple(units(step)[p,:3])==(2,code,0) and units(step)[p,5]==item["slot"]+1,
                "Wrong slot")
        before[code] += 1
        if item["merge"]:
            before[family[0]] -= 3
            before[family[1]] += 1
        require(min(before.values())>=0 and run.round[step+1]==first and
                counts(step+1)==before,"No matching acquisition")
    frames = {}
    last = None
    nonlast = 0
    with (folder/"boards.jsonl").open(encoding="utf-8-sig") as stream:
        for line in stream:
            row = json.loads(line)
            st,us = row["q"]["st"],row["q"]["us"]
            r = st["round"]
            if st["band"]!="band_bonus" or not first<=r<=14:
                continue
            require(st["seed"]==q["seed"] and r not in frames,"Changed board identity")
            _,cores = retain._frame(st,row["a"],g["real"],codes,names)
            steps = np.flatnonzero((run.round[:n]==r) & (types<=9))
            kinds = Counter(types[steps].tolist())
            require(len(steps)==us["steps"] and steps[-1]-steps[0]+1==len(steps)
                    and all(us[k]==kinds[i] for i,k in enumerate(("buys","sells","refreshes"),1))
                    and kinds[0]==1 and types[steps[-1]]==0,"Unconfirmed economics")
            final = [codes[c[4]] for c in row["a"]["board"] if c[3]=="chess"]
            frames[r] = dict(steps=len(steps),sales=us["sells"],fielded=any(c in family for c in final),
                             cores=len(cores),capped=False,aborted=False)
            for j in steps[types[steps]==2]:
                c = int(ids[idx[j]])
                if j<=step or c not in family:
                    continue
                p,other = ptr[idx[j]]
                held = counts(j)
                require(0<p<len(units(j)) and other==-1 and tuple(units(j)[p,:2])==(1,c)
                        and units(j)[p,11] in (1,2,3) and held[c]>0,"Unbound sale")
                held[c] -= 1
                require(counts(j+1)==held,"Sale without inventory change")
                if sum(held.values()):
                    nonlast += 1
                elif last is None:
                    last = r
    return dict(**team,**frame_counts(first,frames,len(g["real"]["lp"])),nonLastSales=nonlast,
                lastSale=True if last else False if 14 in frames else None,blocks=0,saleRound=last)


def example(home,out,q,pair,held):
    require(q["seed"]==pair["seed"]==held["seed"],"Different opening")
    arms = {}
    for arm in ACTIONS:
        src = home if arm=="refresh" else out/early.bound(q,arm)
        arms[arm] = trace(src,q,arm,pair[arm])
    arms["retain"] = protected(q,held)
    # A sale at the very last step of a truncated trajectory would need separate evidence.
    require(bool(arms["retain"]["blocks"])==(arms["buy"]["lastSale"] is True),
            "First protected action does not match the buy-only sale")
    return arms
