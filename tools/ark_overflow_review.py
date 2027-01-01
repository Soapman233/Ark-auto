"""Verify the first fork, action receipts, inventory and all later vetoes of the item trial."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_overflow_trial as trial
from ark_overflow_trial import audit,branch,digest,expansion,read,require,retain,_inputs
from ark_swap_review import paired


def inventory(result):
    losses,steps,capped,fielded = [],0,0,0
    for k,f in result["rounds"].items():
        if not f["reached"]:
            continue
        if f["uid"]["layout"] and not f["uid"]["cleanup"]:
            losses.append(int(k))
        fielded += int(f["fielded"])
        steps += f["steps"]
        capped += int(f["capped"] or f["aborted"])
    return dict(**result["team"],losses=losses,steps=steps,fielded=fielded,capped=capped)


def actions(events):
    seen = {}
    for e in events:
        require(e["step"] not in seen,"Repeated override")
        seen[e["step"]] = e
    return seen


def changes(sales,items):
    marks = []
    for i in sorted(sales.keys()|items.keys()):
        event = (sales|items)[i]
        if i in sales and i in items:
            for k in ("expected","alternative","round","original","appliedChoice","count","seed"):
                require(sales[i][k]==items[i][k],"Contradictory receipts")
        marks.append((i,event["expected"],event["alternative"]))
    return tuple(marks)


def verify_choices(dst,task,run,timings,receipts,sales,items):
    import numpy as np
    family = task["family"]
    ids = np.memmap(dst/"cA.u16",mode="r",dtype="<u2")
    found_sales,found_items = set(),set()
    book = range(1,len(retain._book()[0])+1)
    for i,cost in timings.items():
        if i<task["first"]["step"]:
            continue
        before,after = receipts[i]
        lo,hi = map(int,run.koff[i:i+2])
        best = int(run.lg[lo:hi].argmax())
        actual = int(run.a[i])
        kind,code = int(run.ct[lo+best]),int(ids[lo+best])
        candidate = best
        risk = sale = None
        current = retain.inventory(before,book)
        held = [(u,c,z) for u,(c,z) in current.items() if c in family]
        target = {}
        if i==task["first"]["step"]:
            candidate = task["first"]["alternative"]
            merge = retain._identify(_inputs(dst,i),task)
            retain.acquired(current,retain.inventory(after,book),family,task["code"],merge)
            target = dict(uid=0,code=task["code"],zone=0)
        elif kind==2 and code in family:
            sale = retain.last_sale(_inputs(dst,i),best,family,i)
            if sale:
                require(len(held)==1 and held[0][1:]==(code,sale["zone"]),"Wrong protected UID")
                target = dict(uid=held[0][0],code=code,zone=sale["zone"])
                candidate = sale["second"]["alternative"]
        expected = candidate
        if run.ct[lo+candidate]==8:
            inputs = _inputs(dst,i)
            risk = trial.warning(inputs,family,candidate)
            if risk:
                expected = trial.alternate(inputs,family)
        require(expected==actual,"Wrong fallback choice")
        mark = dict(step=i,count=hi-lo,round=before["round"],seed=task["seed"],
                    expected=best,alternative=expected)
        consumed = 0
        if target:
            event = sales[i]
            retain._override(event,before,after,mark,**target,kind=retain.KINDS[int(run.ct[lo+actual])])
            found_sales.add(i)
            consumed += event["ns"]
        if risk:
            e = items[i]
            require(type(e["ns"]) is int and e["ns"]>=0 and before["room"]==risk["room"]
                    and len(held)==1 and held[0][1:]==(risk["code"],2)
                    and after["ok"] and before["act"]==after["act"]==e["appliedChoice"]
                    and json.loads(e["proposedChoice"])["kind"]=="equip"
                    and json.loads(e["appliedChoice"])["kind"]==retain.KINDS[int(run.ct[lo+actual])]
                    and (target or e["original"]==e["proposedChoice"]),"Bad overflow receipt")
            observed = {k:v for k,v in e.items() if k not in ("ns","original","appliedChoice","proposedChoice")}
            audit.match(observed,dict(mark,**risk,proposed=candidate),"Wrong item binding")
            found_items.add(i)
            consumed += e["ns"]
        require(consumed<=cost,"Impossible veto time")
    require(found_sales==sales.keys() and found_items==items.keys(),"Unmatched receipt")


def verify(batch,r,base):
    import numpy as np
    task = r["task"]
    s = task["seed"]
    previous = inventory(base)
    before = dict(group=r["group"],seed=s,baseline=previous)
    if not r["change"]:
        return dict(before,trial=previous,changes=0,overlap=0)
    src = batch/r["group"]/str(s)
    dst = trial.destination(batch/"overflow",r)
    bands = read(src/"plan.json")["settings"]["ECON_COOP_BANDS"].split(",")
    sales = actions(retain.raw(dst,b"ARK_RETAIN "))
    items = actions(retain.raw(dst,b"ARK_OVERFLOW "))
    first = dict(r["change"])
    first.pop("risk")
    require(min(items)==first["step"] and items[min(items)]["proposed"]==first["expected"],
            "Different first avoidance")
    old,base_events = audit.trajectory(src,[s],bands,np,changes=changes(actions(base["changes"]),{}))
    new,new_events = audit.trajectory(dst,[s],bands,np,changes=changes(sales,items))
    audit.confirm_prefix(base_events[s][1],new_events[s][1],first)
    audit.check_peers(old,new,old.games,new.games,first["round"])
    audit.match(base["team"],branch.team(old.games,s)[1],"Wrong parent settlement")
    retain._index(read(dst/"plan.json"),new.games)
    holds,steps,finish = retain.receipts(dst,s)
    require(not holds,"Unexpected intervention")
    times = retain._economic_steps(new,steps,retain.raw(dst,b"ARK_COST "),task)
    verify_choices(dst,task,new,times,steps,sales,items)
    frames = retain._rounds(dst,task,new,steps,finish,times,list(sales.values()))
    current = inventory(dict(rounds=frames,team=branch.team(new.games,s)[1]))
    for rnd in current["losses"]:
        a,b = finish[rnd]["layout"],finish[rnd]["cleanup"]
        lost = {c[0] for c in a["cards"]}-{c[0] for c in b["cards"]}
        require(lost and len(lost)==b["sold"]-a["sold"],"Unconfirmed cleanup")
    return dict(before,trial=current,changes=len(items),overlap=len(items.keys()&sales.keys()))


def summarize(rows):
    require(len({r["seed"] for r in rows})==len(rows),"Repeated treatment")
    totals = {}
    for arm in ("baseline","trial"):
        totals[arm] = dict(lostRounds=sum(len(r[arm]["losses"]) for r in rows),
                           lostGames=sum(bool(r[arm]["losses"]) for r in rows),
                           **{k:sum(r[arm][k] for r in rows) for k in ("steps","capped","fielded")})
    metrics = {k:paired([r["baseline"][k] for r in rows],[r["trial"][k] for r in rows])
               for k in ("win","hid","hcl")}
    return dict(eligible=sum(bool(r["changes"]) for r in rows),overlap=sum(r["overlap"] for r in rows),
                interventions=sum(r["changes"] for r in rows),**totals,**metrics)


def evaluate(batch,save,jobs):
    schedule = trial.run(batch,"verify",jobs)
    base = {}
    for key,(_,_,cases) in trial.TRAINING.items():
        base[key] = {v["seed"]:v for v in read(batch/key/"report.json")[cases]}
    def one(r):
        return verify(batch,r,base[r["group"]][r["task"]["seed"]])
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(one,schedule))
    summary = {k:summarize([r for r in rows if r["group"]==k]) for k in trial.TRAINING}
    report = dict(summary=summary,results=rows,verifiedLive=False,deviceInputs=0,
                  plan=digest(batch/"overflow/frozen.json"),script=digest(Path(__file__)))
    expansion.seal(batch/"overflow/report.json",report,"launch" if save else "verify")
    print(summary)
    return report


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("batch",type=Path)
    cli.add_argument("--save",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,5),default=3)
    args = cli.parse_args()
    evaluate(args.batch.resolve(),args.save,args.jobs)
