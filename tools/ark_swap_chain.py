"""Separate first and second substitutions on the training split without outcome selection."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_swap_chain_build as engine
import ark_swap_cost_fit as fit
import ark_swap_second as second
from ark_hidden_audit import raw
from ark_swap_complete import audit,branch,collect,digest,read,require

PIN="f182cfe7b8684bd4f6e0e9dff2861d78178decc077b29a466593e8e26d586e78"


def swaps(folder):
    rounds=(folder/"round.i16").read_bytes()
    ks=(folder/"kc.i32").read_bytes()
    types=(folder/"ct.u8").read_bytes()
    choices=(folder/"a.i16").read_bytes()
    logits=(folder/"lg.f32").read_bytes()
    k=0
    result=[]
    last=-1
    for j,(rnd,) in enumerate(struct.iter_unpack("<h",rounds)):
        if rnd<last or rnd>13:
            break
        last=rnd
        n,=struct.unpack_from("<i",ks,j*4)
        ct=types[k:k+n]
        require(0<len(ct)==n,"Truncated action")
        if rnd==13 and 15 in ct:
            require(ct==bytes([15])*n and 2<=n<=8,"Malformed swap")
            scores=struct.unpack_from("<"+str(n)+"f",logits,4*k)
            pick,=struct.unpack_from("<h",choices,j*2)
            require(0<=pick<n and all(map(fit.policy.number,scores)),"Bad scores or index")
            result.append(dict(step=j,round=13,count=n,expected=max(range(n),key=scores.__getitem__),alternative=pick))
            if pick==0:
                break
        k+=n
    return result


def schedule(source,prior,latest,cost):
    base=collect.freeze(source,"train")
    audit.match(base,read(prior/"train/frozen.json"),"Different training controls")
    model=read(cost/"cost-model.json")
    audit.match(model["provenance"],fit.provenance(prior,latest,cost),"Different R13 inputs")
    cohorts={g["seed"]:g["cohort"] for g in base["groups"]}
    seen=set()
    jobs=[]
    skipped=[]
    folders=dict(swap=prior/"swap",wins=latest/"wins",early=latest/"early",extra=cost/"extra")
    for name,parent in folders.items():
        for g in read(parent/"report.json")["results"]:
            s,i=g["seed"],g["index"]
            require(s in cohorts and (s,i) not in seen,"Foreign or repeated observation")
            seen.add((s,i))
            if i==0:
                continue
            path=parent/f"{s}-{i}"
            actions=swaps(path)
            a=actions[0]
            require(a["alternative"]==i!=a["expected"] and all(t["expected"]==t["alternative"]
                    for t in actions[1:]),"Wrong policy")
            if len(actions)<2 or not actions[1]["alternative"]:
                continue
            require(len(actions)<=3 and actions[1]["step"]==a["step"]+1,"Nonconsecutive choices")
            task=dict(seed=s,cohort=cohorts[s],first=a,second=dict(actions[1],alternative=0))
            if len(actions)==3 and actions[2]["alternative"]:
                skipped.append(task)
            else:
                jobs.append((task,name))
    jobs.sort(key=lambda item:(item[0]["seed"],item[0]["first"]["alternative"]))
    require(len(seen)==753 and len(jobs)==92 and len(skipped)==2,"Different action coverage")
    # Compact, key-ordered rows produced by an independent training-only index.
    items=[g for g,_ in jobs]
    import hashlib
    require(hashlib.sha256(json.dumps(items,separators=(",",":")).encode()).hexdigest()==PIN,
            "Different second-decision schedule")
    return jobs,folders,skipped


def label(plan):
    return tuple(plan[k] for k in ("step","expected","alternative"))


def one(folders,prior,out,exe,sha,entry,launch):
    import numpy as np
    task,name=entry
    s=task["seed"]
    a,b=task["first"],task["second"]
    i=a["alternative"]
    control=prior/"train"/str(s)
    stem=f"{s}-{i}"
    follow=folders[name]/stem
    dst=out/stem
    spec=read(control/"plan.json")
    spec["args"][:2]=[str(exe),str(dst)]
    spec["settings"].update(SH_PREP_DUMP=str(dst/"boards.jsonl"),
                            ARK_SWAP_CHAIN=json.dumps(dict(seed=s,first=a,second=b)))
    spec["engine"]=sha
    if launch:
        collect.run(dst,spec)
    audit.match(read(dst/"plan.json"),spec,"Unexpected invocation")
    audit.check_log(dst,1)
    events=raw(dst,b"ARK_CHAIN ")
    require(len(events)==2,"Missing intervention")
    for event,mark in zip(events,(a,b)):
        for key,idx in (("original",mark["expected"]),("appliedChoice",mark["alternative"])):
            op=json.loads(event.pop(key))
            require(op["kind"]==("swap" if idx else "stay"),"Incorrect action kind")
        audit.match(event,dict(mark,seed=s),"Different action")
    old,=raw(follow,b"ARK_BRANCH ")
    audit.match(json.loads(old["appliedChoice"]),json.loads(raw(dst,b"ARK_CHAIN ")[0]["appliedChoice"]),
                "Different first operator")
    bands=spec["settings"]["ECON_COOP_BANDS"].split(",")
    before,x=audit.trajectory(control,[s],bands,np)
    greedy,y=audit.trajectory(follow,[s],bands,np,plan=a)
    cut,z=audit.trajectory(dst,[s],bands,np,changes=(label(a),label(b)))
    audit.confirm_prefix(x[s][1],y[s][1],a)
    audit.confirm_prefix(y[s][1],z[s][1],b)
    audit.check_peers(before,greedy,before.games,greedy.games,13)
    audit.check_peers(greedy,cut,greedy.games,cut.games,13)
    stop=control if a["expected"]==0 else next(p/f"{s}-0" for p in folders.values() if (p/f"{s}-0").exists())
    results=dict(stay=fit.outcome(stop,s,0),once=fit.outcome(dst,s,i),twice=fit.outcome(follow,s,i))
    require([r["exchanges"] for r in results.values()]==[0,1,2],"Not a binary follow-up")
    return dict(seed=s,first=i,cohort=task["cohort"],**results)


def run(source,prior,latest,cost,out,jobs,launch):
    tasks,folders,skipped=schedule(source,prior,latest,cost)
    exe=engine.build(verify=True)
    sha=digest(exe)
    frozen=dict(tasks=[dict(case=t,origin=n) for t,n in tasks],excluded=skipped,pin=PIN,
                engine=sha,script=digest(Path(__file__)),trainingOnly=True,deviceInputs=0,verifiedLive=False)
    if launch:
        out.mkdir(parents=True,exist_ok=False)
        branch.save(out/"frozen.json",frozen)
    audit.match(read(out/"frozen.json"),frozen,"Unknown schedule")
    print("Locked",len(tasks),digest(out/"frozen.json"),flush=True)
    rows=[]
    def check(entry):
        return one(folders,prior,out,exe,sha,entry,launch)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for n,row in enumerate(pool.map(check,tasks),1):
            rows.append(row)
            if n%10==0:
                print(n,flush=True)
    prev=cost/"second-train"
    audit.match(read(prev/"plan.json")["tasks"],second.schedule(source,prior,"train"),"Wrong prior second steps")
    known=read(prev/"report.json")
    require(known["plan"]==digest(prev/"plan.json") and len(known["rows"])==7,"Old count changed")
    for g in known["rows"]:
        rows.append(dict(seed=g["seed"],first=g["first"],cohort=g["cohort"],
                         stay=g["stop"],once=g["once"],twice=g["full"]))
    require(len({(r["seed"],r["first"]) for r in rows})==len(rows),"Repeated route")
    summary=dict(paths=len(rows),openings=len({r["seed"] for r in rows}))
    for arm in ("stay","once","twice"):
        summary[arm]={key:sum(r[arm][key] for r in rows) for key in ("win","hid","hcl","exchanges")}
    report=dict(plan=digest(out/"frozen.json"),prior=digest(prev/"report.json"),summary=summary,rows=rows)
    if launch:
        branch.save(out/"report.json",report)
    audit.match(read(out/"report.json"),report,"Different outcomes")
    print(summary)


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for k in ("source","prior","latest","cost","out"):
        cli.add_argument(k,type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    cli.add_argument("--launch",action="store_true")
    a=cli.parse_args()
    run(a.source.resolve(),a.prior.resolve(),a.latest.resolve(),a.cost.resolve(),a.out.resolve(),a.jobs,a.launch)
