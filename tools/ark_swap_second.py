"""Diagnose a second R13 substitution without re-fitting or choosing new openings."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_hidden_audit import raw
from ark_swap_complete import audit,branch,collect,digest,read,require,swap
import ark_swap_cost_fit as fit


def order(folder):
    state=fit.policy.value.extract(folder)
    if state is None or not state["expected"]:
        return None
    j=state["step"]+1
    n,=struct.unpack_from("<i",(folder/"kc.i32").read_bytes(),4*j)
    k=sum(struct.unpack_from("<"+str(j)+"i",(folder/"kc.i32").read_bytes()))
    ct=(folder/"ct.u8").read_bytes()[k:k+n]
    if 15 not in ct:
        return None
    rnd,=struct.unpack_from("<h",(folder/"round.i16").read_bytes(),2*j)
    a,=struct.unpack_from("<h",(folder/"a.i16").read_bytes(),2*j)
    best=max(enumerate(struct.unpack_from("<"+str(n)+"f",(folder/"lg.f32").read_bytes(),4*k)),
             key=lambda row:row[1])[0]
    require(ct==bytes([15])*n and 2<=n<=8 and a==best and rnd==13,"Incomplete second decision")
    if not a:
        return None
    return dict(first=state["expected"],second=dict(step=j,count=n,round=13,expected=a,alternative=0))


def schedule(source,prior,split):
    folder=prior/split
    plan=collect.freeze(source,split)
    audit.match(read(folder/"frozen.json"),plan,"Wrong split")
    control=collect.build(verify=True)
    tasks=[]
    for g in plan["groups"]:
        p=folder/str(g["seed"])
        audit.match(read(p/"plan.json"),collect.invocation(control,p,plan,g),"Unknown seed")
        audit.check_log(p,1)
        mark=order(p)
        first=read(p/"games.json")["games"][0]
        count=fit.exchanges(first["real"].get("sw",[]))
        require((count>=2)==bool(mark),"Missing double swap")
        if mark:
            tasks.append(dict(seed=g["seed"],cohort=g["cohort"],**mark))
    return tasks


def one(prior,latest,root,split,task,out,engine,sha,launch):
    import numpy as np
    seed=task["seed"]
    mark=task["second"]
    src=prior/split/str(seed)
    dst=out/str(seed)
    spec=read(src/"plan.json")
    spec["args"][:2]=[str(engine),str(dst)]
    spec["settings"].update(SH_PREP_DUMP=str(dst/"boards.jsonl"),ARK_OFFLINE_BRANCH=json.dumps({str(seed):mark}))
    spec["engine"]=sha
    if launch:
        collect.run(dst,spec)
    audit.match(read(dst/"plan.json"),spec,"Wrong continuation")
    log=json.loads((dst/"engine.log").read_bytes().splitlines()[-1])
    require(log["games"]==4 and log["errors"]==log["gen"]["errors"]==log["gen"]["fallback"]==0,
            "Incomplete branch")
    event,=raw(dst,b"ARK_BRANCH ")
    first=json.loads(event.pop("original"))
    require(first["kind"]=="swap" and json.loads(event.pop("appliedChoice"))==dict(kind="stay"),
            "Different intervention")
    audit.match(event,dict(mark,seed=seed,band="band_bonus"),"Different decision")
    bands=spec["settings"]["ECON_COOP_BANDS"].split(",")
    before,original=audit.trajectory(src,[seed],bands,np)
    after,changed=audit.trajectory(dst,[seed],bands,np,plan=mark)
    audit.confirm_prefix(original[seed][1],changed[seed][1],mark)
    audit.check_peers(before,after,before.games,after.games,13)
    for result,idx in ((original,mark["expected"]),(changed,0)):
        record,=[r for r in result[seed][0]["real"]["sw"] if r["r"]==13 and r["k"]==1]
        require(record["a"]==idx and record["n"]==mark["count"],"Wrong second choice")
    paths=[prior/"swap",latest/"wins",latest/"early",root/"extra"] if split=="train" else [root/"compare"]
    prior_arm,=[p for p in paths if (p/(str(seed)+"-0")).is_dir()]
    obs=fit.policy.value.extract(src)
    case=dict(seed=seed,step=obs["step"],count=obs["count"],round=13,expected=task["first"],
              arms=dict(stay=0),baseline=None)
    swap.one(prior/split,prior_arm,engine,sha,case,0,False)
    stop=fit.outcome(prior_arm/(str(seed)+"-0"),seed,0)
    once=fit.outcome(dst,seed,task["first"])
    full=fit.outcome(src,seed,task["first"])
    require(stop["exchanges"]==0 and once["exchanges"]==1 and full["exchanges"]>=2,"Wrong action count")
    return dict(**task,stop=stop,once=once,full=full)


def run(source,prior,latest,root,split,jobs,launch):
    tasks=schedule(source,prior,split)
    engine,sha=audit.offline_engine()
    dest=root/("second-"+split)
    spec=dict(split=split,tasks=tasks,engine=sha,script=digest(Path(__file__)),offline=True,
              verifiedLive=False,deviceInputs=0,diagnostic=True,independent=False)
    if launch:
        dest.mkdir(parents=True,exist_ok=False)
        branch.save(dest/"plan.json",spec)
    audit.match(read(dest/"plan.json"),spec,"Different cases")
    print(split,len(tasks),flush=True)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows=list(pool.map(lambda t:one(prior,latest,root,split,t,dest,engine,sha,launch),tasks))
    report=dict(plan=digest(dest/"plan.json"),rows=rows)
    if launch:
        branch.save(dest/"report.json",report)
    audit.match(read(dest/"report.json"),report,"Different follow-up results")
    for name in ("stop","once","full"):
        print(name,[sum(row[name][k] for row in rows) for k in ("win","hid","hcl","exchanges")])


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for k in ("source","prior","latest","root"):
        cli.add_argument(k,type=Path)
    cli.add_argument("split",choices=("train","development"))
    cli.add_argument("--jobs",type=int,choices=range(1,5),default=2)
    cli.add_argument("--launch",action="store_true")
    a=cli.parse_args()
    run(a.source.resolve(),a.prior.resolve(),a.latest.resolve(),a.root.resolve(),a.split,a.jobs,a.launch)
