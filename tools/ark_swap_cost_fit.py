"""Estimate complete-round action costs and joint outcomes relative to staying."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_swap_complete as complete
import ark_swap_snapshot as snapshot
import ark_swap_cost as policy
import ark_swap_fit as old
from ark_swap_complete import audit,branch,digest,read,require


def exchanges(rows):
    actions=[r for r in rows if r["r"]==13]
    count=0
    for i,r in enumerate(actions):
        require(i==r["k"]==count and 1<=r["n"]<=8 and 0<=r.get("a",0)<r["n"]
                and ("a" in r or r["n"]==1),"Unconfirmed swap history")
        count+=int(r.get("a",0)>0)
    require(count<=3,"Exceeded swap budget")
    return count


def outcome(folder,seed,index):
    end=old.outcome(folder,seed)
    g=read(folder/"games.json")["games"][0]
    real=g["real"]
    sw=real.get("sw",[])
    a=next((r["a"] for r in sw if r["r"]==13 and r["k"]==0 and r["n"]>1),None)
    require(g["seed"]==seed and g["band"]=="band_bonus" and index==a,"Wrong point or seat")
    return dict(end,damage=real["coop"]["hcDmg"] if real["round"]==15 else None,
                exchanges=exchanges(sw))


def labels(stay,result):
    diff=old.labels(stay,result)
    require(stay["exchanges"]==0 and 1<=result["exchanges"]<=3,"Unobserved stay comparison")
    dmg=None if stay["damage"] is None or result["damage"] is None else result["damage"]-stay["damage"]
    return diff+[dmg,result["exchanges"]]


def data(source,prior,latest,root,jobs):
    complete.run(source,prior,latest,root/"extra",jobs,False)
    table={}
    for folder in (prior/"swap",latest/"wins",latest/"early",root/"extra"):
        report=read(folder/"report.json")
        require(not report.get("quarantine") and report["plan"]==digest(folder/"frozen.json"),"Different labels")
        for row in report["results"]:
            key=row["seed"],row["index"]
            require(key not in table,"Duplicate comparison")
            table[key]=(folder/(str(key[0])+"-"+str(key[1])),row)
    by_seed={}
    for (s,i),r in table.items():
        by_seed.setdefault(s,{})[i]=r
    cases=[]
    for g,record in complete.records(source,prior,latest):
        s=g["seed"]
        original=prior/"train"/str(s)
        obs=snapshot.bind(original,s,record)
        choices=by_seed.pop(s)
        require(g["expected"] not in choices and set(obs["arms"].values())<=(set(choices)|{g["expected"]}),
                "Missing comparison")
        results={g["expected"]:outcome(original,s,g["expected"])}
        for i,(path,r) in choices.items():
            end=outcome(path,s,i)
            require(all(end[k]==r[k] for k in ("win","hid","hcl")),"Changed labels")
            results[i]=end
        rows=[dict(index=i,x=policy.features(obs,i),y=labels(results[0],results[i]))
              for i in sorted(results) if i]
        cases.append(dict(seed=s,cohort=g["cohort"],rows=rows))
    require(not by_seed and len(cases)==388 and sum(len(q["rows"]) for q in cases)==753,"Incomplete training")
    return cases


def fit(cases):
    import numpy as np
    teams=list(branch.ref.COHORTS)
    keys=list(cases[0]["rows"][0]["x"])
    groups=[]
    inputs=[]
    targets=[]
    weights=[]
    for g in cases:
        for r in g["rows"]:
            require(list(r["x"])==keys and len(r["y"])==len(policy.TARGETS),"Schema drift")
            groups.append(g["cohort"])
            inputs.append(list(r["x"].values()))
            targets.append(r["y"])
            weights.append(1/len(g["rows"]))
    x=np.array(inputs,dtype=float)
    y=np.array(targets,dtype=float)
    require(set(groups)==set(teams) and np.isfinite(x).all() and np.isfinite(y[:,[0,1,2,5]]).all(),
            "Missing group or result")
    def solve(skip=None):
        heads=[]
        for j in range(y.shape[1]):
            ok=(np.array(groups)!=skip)&np.isfinite(y[:,j])
            rows=x[ok]
            zt=rows.T*np.array(weights)[ok]
            heads.append(np.linalg.solve(zt@rows+np.eye(x.shape[1])*policy.RULE["ridge"],zt@y[ok,j]))
        return np.column_stack(heads).tolist()
    def count(sign):
        return sum(any(r["y"][2]==sign for r in g["rows"]) for g in cases)
    stats=dict(openings=len(cases),pairs=len(x),recoveries=count(1),regressions=count(-1),
               byTeam=dict(Counter(g["cohort"] for g in cases)),exchanges=dict(Counter(str(int(v)) for v in y[:,5])),
               observed=np.isfinite(y).sum(axis=0).tolist())
    return dict(version=policy.VERSION,rule=policy.RULE,outputs=policy.TARGETS,features=keys,
                weights=solve(),folds=[solve(t) for t in teams],recoveries=count(1),verifiedLive=False,
                deployed=False,offline=True,deviceInputs=0),stats


def provenance(prior,latest,root):
    files=[prior/"train/frozen.json",prior/"swap/report.json",latest/"wins/report.json",
           latest/"early/report.json",root/"extra/report.json",latest/"desk/tokens.jsonl"]
    modules=[Path(__file__),*(Path(v.__file__) for v in
             (policy,complete,snapshot,old,old.board,policy.base,policy.base.roster,policy.value))]
    return dict(code={p.name:digest(p) for p in modules},inputs={p.parent.name:digest(p) for p in files})


def train(source,prior,latest,root,jobs,save):
    cases=data(source,prior,latest,root,jobs)
    model,stats=fit(cases)
    model["provenance"]=provenance(prior,latest,root)
    for name,body in (("cost-model.json",model),("training.json",stats)):
        p=root/name
        if save:
            require(not p.exists(),"Model or stats already exist")
            branch.save(p,body)
        audit.match(read(p),body,"Different model or stats")
    print(stats,digest(root/"cost-model.json"))


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for k in ("source","prior","latest","root"):
        cli.add_argument(k,type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    cli.add_argument("--save",action="store_true")
    a=cli.parse_args()
    train(a.source.resolve(),a.prior.resolve(),a.latest.resolve(),a.root.resolve(),a.jobs,a.save)
