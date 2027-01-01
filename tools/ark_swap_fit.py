"""Train paired R13 outcome deltas, one unit of weight per distinct opening."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_final_board as board
import ark_swap_context as context
import ark_swap_expand as expand
from ark_hidden_swap import audit, branch, digest, read, require


def outcome(folder,seed):
    groups,final=branch.team(read(folder/"games.json")["games"],seed)
    row,=board.summarize(folder)["rows"]
    require(row["seed"]==seed and row["seat"]==0,"Wrong R14 observation")
    return dict(final,core=row["core"],count=row["coreCount"])


def labels(base,arm):
    # A missing R14 board is not a zero-core board. Never assume that the
    # original policy won the main round or made the hidden battle.
    result=[]
    for goal in ("win","hid","hcl"):
        require(type(base[goal]) is type(arm[goal]) is bool,"Invalid game result")
        result.append(int(arm[goal])-int(base[goal]))
    result.append(arm["count"]-base["count"] if None not in (arm["count"],base["count"]) else None)
    return result


def data(source,prior,root,jobs):
    plan=expand.schedule(source,prior)
    expand.swap.run(source,prior/"train",prior/"swap",False,jobs)
    sets=[("matched",prior/"swap",read(prior/"swap/report.json"))]
    for part in ("wins","early"):
        sets.append((part,root/part,expand.execute(source,prior,root/part,part,jobs,False)))
    cases=[]
    for part,path,report in sets:
        index={(g["seed"],g["index"]):g for g in report["results"]}
        expected={(g["seed"],i) for g,i in expand.tasks(plan[part])}
        require(len(index)==len(report["results"]) and set(index)==expected,"Coverage drift")
        for group in plan[part]:
            seed=group["seed"]
            folder=prior/"train"/str(seed)
            if seed in report.get("quarantine",[]):
                continue
            obs=context.observe(folder)
            base=outcome(folder,seed)
            require(base["hcl"]==group["baseline"] and obs["arms"]==group["arms"],"Decision drift")
            rows=[]
            for i in sorted(set(obs["arms"].values())):
                record=index[seed,i]
                end=outcome(path/(str(seed)+"-"+str(i)),seed)
                require(all(record[k]==end[k] for k in ("win","hid","hcl")),"Outcome drift")
                rows.append(dict(index=i,label=labels(base,end),x=context.inputs(obs,i)))
            cases.append(dict(seed=seed,cohort=group["cohort"],rows=rows))
    require(len({g["seed"] for g in cases})==len(cases),"Reused opening")
    return cases


def fit(cases):
    import numpy as np
    cohorts=list(branch.ref.COHORTS)
    keys=list(cases[0]["rows"][0]["x"])
    vectors,targets,weights,groups=[],[],[],[]
    for case in cases:
        for row in case["rows"]:
            require(list(row["x"])==keys,"Schema drift")
            vectors.append(list(row["x"].values()))
            targets.append(row["label"])
            weights.append(1./len(case["rows"]))
            groups.append(case["cohort"])
    require(set(groups)==set(cohorts) and len(cohorts)==context.RULE["rosters"],"Missing team")
    x,y=np.array(vectors),np.array(targets,dtype=float)
    require(np.isfinite(x).all() and np.isfinite(y[:,:3]).all(),"Non-finite result")
    def solve(skip=None):
        heads=[]
        for j in range(y.shape[1]):
            ok=(np.array(groups)!=skip)&np.isfinite(y[:,j])
            z=x[ok]
            zt=z.T*np.array(weights)[ok]
            heads.append(np.linalg.solve(zt@z+np.eye(z.shape[1])*context.RULE["ridge"],zt@y[ok,j]))
        return np.column_stack(heads).tolist()
    def count(sign):
        return sum(any(r["label"][2]==sign for r in g["rows"]) for g in cases)
    return dict(version=context.VERSION,rule=context.RULE,outputs=context.TARGETS,features=keys,cohorts=cohorts,
                weights=solve(),folds=[solve(g) for g in cohorts],recovered=count(1),lost=count(-1),
                openings=len(cases),branches=len(vectors),offline=True,verifiedLive=False,deployed=False,deviceInputs=0)


def provenance(prior,root):
    files=[prior/"train/frozen.json",prior/"swap/report.json",root/"wins/report.json",root/"early/report.json"]
    modules=[Path(__file__),*(Path(m.__file__) for m in (context,context.prior,context.roster,expand,board))]
    return dict(sources={f.parent.name:digest(f) for f in files},
                code={m.name:digest(m) for m in modules})


def train(source,prior,root,jobs,save):
    cases=data(source,prior,root,jobs)
    model=dict(fit(cases),provenance=provenance(prior,root))
    report=[]
    for case in cases:
        if any(any(v for v in r["label"][:3]) for r in case["rows"]):
            report.append(dict(seed=case["seed"],cohort=case["cohort"],
                               results=[[r["index"],r["label"]] for r in case["rows"]]))
    metrics=dict({k:model[k] for k in ("openings","branches","recovered","lost")},
                 cohorts=dict(Counter(g["cohort"] for g in cases)),changes=report)
    if save:
        require(not (root/"context-model.json").exists(),"Model already frozen")
        branch.save(root/"context-model.json",model)
        branch.save(root/"context-training.json",metrics)
    audit.match(read(root/"context-model.json"),model,"Weight drift")
    audit.match(read(root/"context-training.json"),metrics,"Report drift")
    print({k:v for k,v in metrics.items() if k!="changes"},digest(root/"context-model.json"),flush=True)


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for k in ("source","prior","root"):
        cli.add_argument(k,type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=3)
    cli.add_argument("--save",action="store_true")
    a=cli.parse_args()
    train(a.source.resolve(),a.prior.resolve(),a.root.resolve(),a.jobs,a.save)
