"""Train on the matched R13 curriculum. Lock proposals before playing changed development games."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_hidden_swap as swap
from ark_hidden_swap import audit, branch, build, collect, digest, read, require
import ark_swap_value as value


def fit(root):
    import numpy as np
    data=root/"swap"
    pairs=read(data/"frozen.json")
    report=read(data/"report.json")
    require(report["plan"]==digest(data/"frozen.json") and pairs["selectedOnOutcome"] is True,
            "Expected matched training openings only")
    groups={g["seed"]:g for g in pairs["groups"]}
    counts=Counter(r["seed"] for r in report["results"])
    require(set(groups)==set(counts) and len(groups)==len(pairs["groups"]),"Duplicate or missing opening")
    xs,ys,ws,rosters=[],[],[],[]
    benefited=set()
    for r in report["results"]:
        seed=r["seed"]
        group=groups[seed]
        obs=value.extract(root/"train"/str(seed))
        require(obs["step"]==group["step"] and obs["expected"]==group["expected"] and
                r["index"] in group["arms"].values(),"Wrong decision")
        xs.append(value.vector(obs,r["index"]))
        ys.append([int(r["win"])-1,int(r["hid"])-1,int(r["hcl"])-int(r["original"])])
        ws.append(1/counts[seed])
        rosters.append(group["cohort"])
        if r["hcl"] and not r["original"]:
            benefited.add(seed)
    order=list(branch.ref.COHORTS)
    require(set(order)==set(rosters) and all(list(x)==list(xs[0]) for x in xs),"Missing roster or feature")
    x=np.array([list(v.values()) for v in xs])
    y=np.array(ys,dtype=float)
    def solve(omit=None):
        w=np.array(ws)*(np.array(rosters)!=omit)
        xt=x.T*w
        return np.linalg.solve(xt@x+value.RULE["ridge"]*np.eye(x.shape[1]),xt@y).tolist()
    return dict(version=value.VERSION,outputs=value.OUTPUTS,keys=list(xs[0]),rule=value.RULE,weights=solve(),
                folds=[solve(k) for k in order],cohorts=order,beneficialSeeds=len(benefited),
                training=digest(data/"report.json"),policy=digest(Path(value.__file__)),trainer=digest(Path(__file__)),
                selectedOnOutcome=True,offline=True,deployed=False,verifiedLive=False,deviceInputs=0)


def proposals(source,root,model):
    plan=collect.freeze(source,"development")
    audit.match(read(root/"development/frozen.json"),plan,"Wrong development plan")
    engine=build(verify=True)
    choices=[]
    for g in plan["groups"]:
        folder=root/"development"/str(g["seed"])
        audit.match(read(folder/"plan.json"),collect.invocation(engine,folder,plan,g),"Settings drift")
        picked=value.choose(model,value.extract(folder))
        choices.append(dict(seed=g["seed"],cohort=g["cohort"],choice=picked))
    return choices


def run(source,root,out,jobs,launch):
    swap.run(source,root/"train",root/"swap",False,jobs)
    model=fit(root)
    if launch:
        out.mkdir(parents=True,exist_ok=False)
        branch.save(out/"model.json",model)
    audit.match(read(out/"model.json"),model,"Model drift")
    engine,sha=audit.offline_engine()
    predictions=dict(model=digest(out/"model.json"),engine=sha,choices=proposals(source,root,model),
                     development=digest(root/"development/frozen.json"),independentBenchmark=False)
    if launch:
        branch.save(out/"forecast.json",predictions)
    audit.match(read(out/"forecast.json"),predictions,"Forecast drift")
    choices=predictions["choices"]
    changed=[g for g in choices if (p:=g["choice"]) is not None and p["alternative"]!=p["expected"]]
    print(len(choices),"openings",len(changed),"changed",digest(out/"forecast.json"),flush=True)

    def score(g):
        seed=g["seed"]
        folder=root/"development"/str(seed)
        audit.check_log(folder,1)
        _,base=branch.team(read(folder/"games.json")["games"],seed)
        outcome=base
        if g in changed:
            p=g["choice"]
            case=dict(p,seed=seed,arms={"model":p["alternative"]},baseline=base["hcl"])
            final=swap.one(root/"development",out,engine,sha,case,p["alternative"],launch)
            outcome={k:final[k] for k in base}
        return dict(seed=seed,original=base,model=outcome,changed=g in changed)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        cases=list(pool.map(score,choices))
    report=dict(forecast=digest(out/"forecast.json"),openings=len(choices),changed=len(changed),
                eligible=sum(g["choice"] is not None for g in choices),independentBenchmark=False,
                offline=True,deployed=False,verifiedLive=False,deviceInputs=0,
                differences=[r for r in cases if r["original"]!=r["model"]])
    for arm in ("original","model"):
        report[arm]={k:sum(g[arm][k] for g in cases) for k in ("win","hid","hcl")}
    if launch:
        branch.save(out/"report.json",report)
    audit.match(read(out/"report.json"),report,"Outcomes drifted")
    print(report["original"],report["model"],flush=True)


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for k in ("source","root","out"):
        cli.add_argument(k,type=Path)
    cli.add_argument("--launch",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    a=cli.parse_args()
    run(a.source.resolve(),a.root.resolve(),a.out.resolve(),a.jobs,a.launch)
