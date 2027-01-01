"""Check the single intervention, then follow the deployed UID and the family separately."""
from argparse import ArgumentParser
from collections import Counter
from math import ceil
from pathlib import Path
from statistics import median
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_defer as defer
import ark_guard_check as guard
import ark_guard_rounds as rounds
from ark_defer import audit, digest, expansion, labels, point, require, retain, run


def resale(actions,mark):
    """Count a sale only when the exact UID was present, disappeared, and the counter rose."""
    uid,code,j = mark["uid"],mark["code"],mark["step"]
    sale = None
    for step,(a,b) in actions.items():
        if step<j or a["round"]>14:
            continue
        if json.loads(a["act"])!=dict(kind="sell",uid=uid) or not b["ok"]:
            continue
        require(sale is None and b["sold"]==a["sold"]+1 and a["act"]==b["act"]
                and a["round"]==b["round"] and any(u==uid and k==code for u,k,_ in a["cards"])
                and all(u!=uid for u,_,_ in b["cards"]),"Ambiguous resale")
        sale = dict(step=step,round=a["round"],gap=step-j,sameRound=mark["round"]==a["round"])
    return sale


def position(state,uid):
    """An unreached round is different from a reached round with the original UID gone."""
    if not state["reached"]:
        return None
    return next((z for u,_,z in state["uid"]["end"] if u==uid),0)


def check_replacement(event,mark,prior,now):
    before,after = now
    require({k:v for k,v in prior.items() if k!="act"}=={k:v for k,v in before.items() if k!="act"}
            and event["original"]==prior["act"] and event["appliedChoice"]==before["act"]==after["act"]
            and json.loads(before["act"])["kind"]==mark["kind"]!="sell"
            and after["ok"] and type(event["ns"]) is int and event["ns"]>=0,"Unconfirmed deferral")
    audit.match({k:v for k,v in event.items() if k not in ("original","appliedChoice","ns")},
                {k:v for k,v in mark.items() if k!="kind"},"Incorrect receipt")


def side(folder,q,mark,bands,np,*,deferred):
    c, = q["choices"]
    s,j,uid = q["seed"],mark["step"],mark["uid"]
    movement = retain.raw(folder,b"ARK_DEPLOY ")
    events = retain.raw(folder,b"ARK_DEFER ")
    require(len(events)==int(deferred) and movement[-1]["step"]==j-1,"Unexpected intervention")
    edits = [labels.point.receipt(q,c)["plan"]]+[v for v in movement if v["alternative"]!=v["expected"]]+events
    overrides = tuple((m["step"],m["expected"],m["alternative"]) for m in edits)
    result,trace = audit.trajectory(folder,[s],bands,np,changes=overrides)
    tracking = guard.follow(folder,q,c,result,True)
    require(tracking["uid"]==uid and tracking["instant"],"Wrong fielded UID")
    _,actions,finish = retain.receipts(folder,s)
    clocks = guard.shield._timings(result,q,actions,retain.raw(folder,b"ARK_COST "))
    info = defer.alternative(point._inputs(folder,j),c["code"],q["round"])
    audit.match(info,{k:mark[k] for k in info},"Different alternative")
    if deferred:
        require(events[0]["ns"]<=clocks[j],"Invalid clock")
    else:
        require(defer.same_sale(actions[j],uid,c["code"],q["round"]),"Missing baseline sale")
    family = labels.catalog()[2][c["code"]]
    each = rounds.verify(folder,q,result,actions,finish,clocks,events,family)
    end = position(each[str(q["round"])],uid)
    late = position(each["14"],uid)
    sale = resale(actions,mark)
    require(tracking["final"]==(end==1) and tracking["kept"]==bool(end)
            and tracking["sold"]==bool(sale and sale["sameRound"]),"Tracking mismatch")
    if sale:
        require(not late and (not sale["sameRound"] or not end),"Sold UID still present")
    out = labels.observe(folder,q,c,result,np)
    require(out["r14"]==(late is not None),"R14 mismatch")
    stats = dict(out,sale=sale,afterAction=next((z for u,_,z in actions[j][1]["cards"] if u==uid),0),
                 endPosition=end,r14Position=late,r14FamilyOnBoard=each["14"].get("fielded"),
                 decisionNs=clocks[j],rounds=each)
    return stats,result,trace[s][1],movement,actions[j],events


def verify(root,row,np,*,baseline_only=False):
    q,mark = row["q"],row["mark"]
    c, = q["choices"]
    s = q["seed"]
    src = run.path(root/"field",q,c)
    home = root/"train"/str(s)
    game,original,bands = labels.base(home,q,np)
    audit.match(point._inputs(home,q["step"])[-1],q["fingerprint"],"Wrong original state")
    old,before,trace,moves,prior,_ = side(src,q,mark,bands,np,deferred=False)
    audit.confirm_prefix(original[s][1],trace,labels.point.receipt(q,c)["plan"])
    audit.check_peers(game,before,game.games,before.games,q["round"])
    if baseline_only:
        return old
    dst = root/"defer/cases"/str(s)
    new,after,changed,actual,now,events = side(dst,q,mark,bands,np,deferred=True)
    audit.match(actual,moves,"Deployment drift")
    audit.confirm_prefix(trace,changed,retain.mark(mark))
    audit.check_peers(before,after,before.games,after.games,q["round"])
    check_replacement(events[0],mark,prior[0],now)
    return dict(seed=s,mark=mark,deployment=moves,receipt=events[0],
                prefix=trace[mark["step"]],control=old,deferred=new)


def summary(rows):
    n = len(rows)
    conditions = {
        "nextStepSale":lambda x:bool(x["sale"] and x["sale"]["gap"]==1),
        "sameRoundSale":lambda x:bool(x["sale"] and x["sale"]["sameRound"]),
        "saleByR14":lambda x:bool(x["sale"]),
        "retainedAtDecision":lambda x:x["afterAction"]!=0,
        "inHandOrFieldAtEnd":lambda x:x["endPosition"] in (1,2),
        "onBoardAtEnd":lambda x:x["endPosition"]==1,
        "reached14":lambda x:x["r14"],
        "onBoard14":lambda x:x["r14Position"]==1 if x["r14"] else None,
        "family14":lambda x:x["r14FamilyOnBoard"],
        "win":lambda x:x["win"],"hidden":lambda x:x["hid"],"clear":lambda x:x["hcl"]}
    comparisons = {}
    for name,predicate in conditions.items():
        a = {r["seed"]:predicate(r["control"]) for r in rows}
        b = {r["seed"]:predicate(r["deferred"]) for r in rows}
        common = [s for s in a if a[s] is not None and b[s] is not None]
        comparisons[name] = dict(before=sum(v is True for v in a.values()),
            after=sum(v is True for v in b.values()),common=len(common),
            gains=[s for s in common if not a[s] and b[s]],losses=[s for s in common if a[s] and not b[s]])
    reached = [r for r in rows if r["control"]["r14"] and r["deferred"]["r14"]]
    deltas = {k:sum(r["deferred"][k]-r["control"][k] for r in reached) for k in ("cores14","r14Life")}
    clocks = sorted(r["receipt"]["ns"] for r in rows)
    stop = {side:{k:sum(v[k] for r in rows for v in r[side]["rounds"].values() if v["reached"])
                  for k in ("steps","failures","capped","aborted")} for side in ("control","deferred")}
    return dict(count=n,branchKinds=dict(Counter(r["mark"]["kind"] for r in rows)),effects=comparisons,
                common14=len(reached),sumDeltas=deltas,termination=stop,
                ns=dict(median=median(clocks),p95=clocks[ceil(.95*n)-1],max=clocks[-1]))


def review(root,*,baseline_only=False,save=False):
    import numpy as np
    data = defer.trial(root,"verify",1,select_only=baseline_only)
    rows = [verify(root,x,np,baseline_only=baseline_only) for x in data["selected"]]
    print("Audited",len(rows),flush=True)
    if baseline_only:
        return
    report = dict(plan=digest(root/"defer/frozen.json"),trainingOnly=True,deviceInputs=0,
                  scripts={Path(m.__file__).name:digest(Path(m.__file__)) for m in
                           (defer,guard,rounds,labels,sys.modules[__name__])},
                  summary=summary(rows),rows=rows)
    print(json.dumps(report["summary"]),flush=True)
    expansion.seal(root/"defer/verified.json",report,"launch" if save else "verify")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("--save",action="store_true")
    cli.add_argument("--baseline-only",action="store_true")
    args = cli.parse_args()
    review(args.root.resolve(),baseline_only=args.baseline_only,save=args.save)
