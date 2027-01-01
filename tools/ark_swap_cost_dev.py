"""Paired R13 development comparison with a desktop, a stop and a learned control."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_swap_cost_fit as fit
from ark_swap_complete import audit,branch,collect,digest,read,require,swap
from ark_swap_review import paired

ARMS=("full","desktop","stay","cost")


def forecast(source,prior,latest,root):
    folder=prior/"development"
    plan=collect.freeze(source,"development")
    audit.match(read(folder/"frozen.json"),plan,"Wrong split")
    capture=read(root/"dev/capture.json")
    model=read(root/"cost-model.json")
    audit.match(model["provenance"],fit.provenance(prior,latest,root),"Different training data")
    data=root/"dev/desktop.jsonl"
    require(capture["plan"]==digest(folder/"frozen.json") and capture["records"]==digest(data)
            and capture["team"] is False and capture["script"]==digest(Path(fit.snapshot.__file__)),
            "Desktop observations changed")
    with data.open(encoding="utf8") as f:
        records={r["seed"]:r["sample"] for r in map(json.loads,f)}
    require(len(records)==capture["captured"],"Duplicate record")
    controls=collect.build(verify=True)
    cases=[]
    for group in plan["groups"]:
        s=group["seed"]
        p=folder/str(s)
        audit.match(read(p/"plan.json"),collect.invocation(controls,p,plan,group),"Wrong control")
        state=fit.policy.value.extract(p)
        if state is None:
            require(s not in records,"Unexpected decision")
            cases.append(dict(**group,arms={k:None for k in ARMS}))
            continue
        record=records.pop(s)
        obs=fit.snapshot.bind(p,s,record)
        selected=fit.policy.choose(model,obs)
        # Check simulator alignment separately. No simulator score, team tensor or
        # applied move is provided to the proposed policy.
        reference=fit.policy.base.roster.extract(p,state)
        ids=[[-1,-1]]+[[o["incoming"]["ptr"],o["outgoing"]["ptr"]] for o in reference["options"][1:]]
        require(record["cp"]==ids and struct.pack("<"+"e"*len(record["ly"]),*record["ly"])==
                b"".join(struct.pack("<144e",*row) for row in state["rows"]),"Different candidate order")
        arms=dict(full=state["expected"],desktop=obs["desktop"],stay=0,cost=selected["index"])
        cases.append(dict(**group,step=state["step"],round=13,count=state["count"],arms=arms,
                          expected=arms["full"],baseline=None,estimates=selected["estimates"]))
    require(not records,"Observation not in schedule")
    _,engine=audit.offline_engine()
    return dict(cases=cases,model=digest(root/"cost-model.json"),observations=digest(data),
                engine=engine,control=digest(folder/"frozen.json"),script=digest(Path(__file__)),
                primary="hcl",unit="opening",development=True,offline=True,independent=False,
                verifiedLive=False,deviceInputs=0,releaseAllowed=False)


def totals(rows,arm,ref="full"):
    def metric(name):
        return paired(*[[r["ends"][a][name] for r in rows] for a in (ref,arm)])
    counts=[r["ends"][arm] for r in rows]
    return dict(n=len(rows),changed=sum(r["arms"][ref]!=r["arms"][arm] for r in rows),
                exchanges=sum(x["exchanges"] for x in counts),win=metric("win"),hid=metric("hid"),hcl=metric("hcl"),
                observed=sum(x["count"] is not None for x in counts),cores=sum(x["count"] or 0 for x in counts),
                formed=None,reversal=None)


def run(source,prior,latest,root,out,jobs,launch):
    frozen=forecast(source,prior,latest,root)
    if launch:
        out.mkdir(parents=True,exist_ok=False)
        branch.save(out/"forecast.json",frozen)
    audit.match(read(out/"forecast.json"),frozen,"Different forecasts")
    todo=[(g,i) for g in frozen["cases"] for i in sorted(set(g["arms"].values())-{g["arms"]["full"]})]
    print("Locked",digest(out/"forecast.json"),"branches",len(todo),flush=True)
    exe,sha=audit.offline_engine()
    folder=prior/"development"
    require(sha==frozen["engine"],"Wrong simulator")
    def check(task):
        g,i=task
        target=out/(str(g["seed"])+"-"+str(i))
        # A completed run may be verified again. Never replace a partial job.
        return swap.one(folder,out,exe,sha,g,i,launch and not target.exists())
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for n,_ in enumerate(pool.map(check,todo),1):
            if n%10==0:
                print(n,flush=True)
    rows=[]
    for case in frozen["cases"]:
        seed=case["seed"]
        arms=case["arms"]
        control=folder/str(seed)
        audit.check_log(control,1)
        outcomes={arms["full"]:fit.outcome(control,seed,arms["full"])}
        for i in sorted(set(arms.values())-set(outcomes)):
            outcomes[i]=fit.outcome(out/(str(seed)+"-"+str(i)),seed,i)
        rows.append(dict(seed=seed,cohort=case["cohort"],arms=arms,
                         ends={k:outcomes[i] for k,i in arms.items()}))
    report=dict(forecast=digest(out/"forecast.json"),branches=len(todo),
                totals={k:totals(rows,k) for k in ARMS},vsDesktop=totals(rows,"cost","desktop"),
                teams={team:totals([r for r in rows if r["cohort"]==team],"cost") for team in branch.ref.COHORTS},
                changedResults=[r for r in rows if len({v["hcl"] for v in r["ends"].values()})>1],
                independent=False,offline=True,verifiedLive=False,deviceInputs=0,releaseAllowed=False)
    for path,body in ((out/"rows.json",rows),(out/"report.json",report)):
        if launch:
            require(not path.exists(),"Existing result")
            branch.save(path,body)
        audit.match(read(path),body,"Different result")
    for k,t in report["totals"].items():
        print(k,[t[o]["candidate"] for o in ("win","hid","hcl")],t["exchanges"],t["changed"])


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for k in ("source","prior","latest","root","out"):
        cli.add_argument(k,type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    cli.add_argument("--launch",action="store_true")
    a=cli.parse_args()
    run(a.source.resolve(),a.prior.resolve(),a.latest.resolve(),a.root.resolve(),a.out.resolve(),a.jobs,a.launch)
