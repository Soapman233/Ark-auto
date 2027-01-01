"""Fit R12 outcome deltas on two disjoint preregistered training cohorts. Offline only."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_buy_expand as extra
import ark_buy_follow as follow
import ark_buy_value as policy
from ark_buy_expand import audit,branch,digest,pairs,read,require


def trace(folder,q,action,result):
    f = follow.follow(folder,q["step"],q["code"])
    require(f["name"]==q["name"] and f["seed"]==q["seed"] and sum(f["before"])==q["owned"]
            and f["action"]==action and (action!="buy" or (f["slot"]==q["slot"] and f["acquired"] is True)),
            "Unconfirmed purchase or mismatched control")
    last = f["firstLastSale"]
    require(last is None or last["removed"] is True,"Unconfirmed last sale")
    final = f["rounds"]["14"]
    first = f["rounds"]["12"]
    sale = True if last else False if final["reached"] else None
    return dict(**result,field=f["fieldedBy14"],lastSale=sale,cores=final["cores"],
                sales=first["sales"],steps=first["steps"],saleRound=last["round"] if last else None,
                fielded=[r["fielded"] for r in f["rounds"].values()],anySale=f["saleCount"]>0,
                immediateMerge=f["merged"])


def labels(base,arm):
    y = []
    for k in policy.TARGETS:
        a,b = base[k],arm[k]
        require(k not in ("win","hid","hcl") or type(a) is type(b) is bool,"Invalid result")
        y.append(None if None in (a,b) else b-a)
    return y


def dataset(src,out,tasks,results):
    require(len(tasks)==len(results) and len({q["seed"] for q in tasks})==len(tasks),"Repeated seeds")
    data = []
    for q,r in zip(tasks,results):
        s = q["seed"]
        require(r["seed"]==s,"Label drift")
        orig = src/str(s)
        obs = policy.observation(orig,q)
        arms = {a:trace(orig if a=="refresh" else pairs.path(out,q,a),q,a,r[a]) for a in pairs.ARMS}
        data.append(dict(seed=s,team=q["cohort"],name=q["name"],duplicate=q["owned"]>0,
                         obs=obs,results=arms))
    return data


def summary(cases):
    out = {}
    for arm in pairs.ARMS:
        rows = [q["results"][arm] for q in cases]
        def flag(v):
            return dict(yes=v.count(True),no=v.count(False),unknown=v.count(None))
        out[arm] = dict(n=len(rows),**{k:flag([r[k] for r in rows]) for k in
                    ("win","hid","hcl","lastSale","anySale","field","immediateMerge")},
                    byRound=[flag([r["fielded"][j] for r in rows]) for j in range(3)],
                    lastRound=dict(Counter(str(r["saleRound"]) for r in rows if r["saleRound"])),
                    coreCounts=dict(Counter(str(r["cores"]) for r in rows)),sales=sum(r["sales"] for r in rows),
                    steps=sum(r["steps"] for r in rows))
    return out


def fit(cases):
    import numpy as np
    teams = list(branch.ref.COHORTS)
    groups = [q["team"] for q in cases]
    require(len(set(q["seed"] for q in cases))==len(cases) and set(groups)==set(teams),
            "Every training opening must have unit weight and belong to one roster")
    model = dict(version=policy.VERSION,offline=True,verifiedLive=False,deployed=False,deviceInputs=0,
                 targets=list(policy.TARGETS),features=list(policy.NAMES),rule=policy.RULE,
                 folds=teams,heads={})
    x = np.asarray([q["obs"]["x"] for q in cases],dtype=float)
    require(x.shape==(len(cases),len(policy.NAMES)) and np.isfinite(x).all(),"Feature drift")
    info = {}
    for arm in policy.ARMS:
        y = np.array([labels(q["results"]["refresh"],q["results"][arm]) for q in cases],dtype=float)
        require(np.isfinite(y[:,[0,1,2,6,7]]).all(),"Missing win or R12 actions")
        def solve(skip=None):
            heads = []
            for target in y.T:
                keep = np.isfinite(target) & (np.asarray(groups)!=skip)
                require(keep.any(),"No observed target")
                a = x[keep]
                heads.append(np.linalg.solve(a.T@a+policy.RULE["ridge"]*np.eye(x.shape[1]),a.T@target[keep]))
            return np.column_stack(heads).tolist()
        model["heads"][arm] = dict(weights=solve(),folds=[solve(name) for name in teams],
                                   gains=int((y[:,2]>0).sum()))
        info[arm] = {k:dict(higher=int((v>0).sum()),lower=int((v<0).sum()),
                            equal=int((v==0).sum()),unknown=int(np.isnan(v).sum()))
                     for k,v in zip(policy.TARGETS,y.T)}
    return model,info


def train(source,prior,root,jobs,save):
    fixed = root/"pairs"
    more = root/"extra"
    first = dataset(prior/"train",fixed,*pairs.run(source,prior/"train",fixed,"verify",jobs))
    print("First",len(first),flush=True)
    second = dataset(more/"refresh",more,*extra.run(source,more,"verify",jobs))
    data = first+second
    model,deltas = fit(data)
    model["sources"] = dict(reports=[digest(p/"report.json") for p in (fixed,more)],
                            names=sorted(set(pairs.points.catalog().values())),
                            code={p.name:digest(p) for p in (Path(__file__),Path(follow.__file__),
                                  Path(policy.__file__),Path(pairs.points.__file__))})
    stats = dict(openings=len(data),byTeam=dict(Counter(q["team"] for q in data)),
                 groups=[len(first),len(second)],arms=summary(data),deltas=deltas,
                 duplicate=summary([q for q in data if q["duplicate"]]),
                 missing=summary([q for q in data if not q["duplicate"]]))
    stats["trainingChoices"] = dict(Counter(policy.choose(model,q["obs"])["arm"] for q in data))
    for name,record in (("labels.json",data),("value.json",model),("training.json",stats)):
        p = root/name
        if save:
            branch.save(p,record)
        audit.match(read(p),record,"Different training artifacts")
    print(stats["openings"],stats["trainingChoices"],deltas,digest(root/"value.json"))
    return model,stats


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("source","prior","root"):
        cli.add_argument(name,type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    cli.add_argument("--save",action="store_true")
    args = cli.parse_args()
    train(args.source.resolve(),args.prior.resolve(),args.root.resolve(),args.jobs,args.save)
