"""Fit paired rescue, regression and shared HP effects on training games only."""
from argparse import ArgumentParser
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_scout_policy as policy
import ark_scout_audit as audit
from ark_scout_collect import branch, digest, expansion, read, require, build, frozen


def pairs(rows):
    for row in rows:
        labels = row.get("labels",[])
        if row["fallback"] or len(labels)<2:
            continue
        options = row["observation"]["options"]
        require(len(labels)==len(options) and row["hcl"] is labels[0]["victory"],"Unequal training labels")
        for j,option in enumerate(labels[1:],1):
            x = policy.features(options[0],options[j],row["observation"]["ways"])
            delta = int(option["victory"])-int(row["hcl"])
            y = [max(0,delta),max(0,-delta),option["share"]-labels[0]["share"]]
            yield row["cohort"],row["seed"],x,y,1./(len(options)-1)


def fit(rows):
    import numpy as np
    cohorts = list(branch.ref.COHORTS)
    require(len({r["seed"] for r in rows})==len(rows) and
            {r["cohort"] for r in rows}==set(cohorts),"Duplicate or incomplete cohort")
    team,seeds,features,labels,weights = zip(*pairs(rows))
    x,y,w = np.array(features),np.array(labels),np.array(weights)
    require(np.isfinite(x).all() and np.isfinite(y).all() and abs(sum(w)-len(set(seeds)))<1e-7,
            "Each training game must have unit weight")
    def solve(exclude=None):
        use = np.array([c!=exclude for c in team])
        xt = x[use].T*w[use]
        return np.linalg.solve(xt@x[use]+policy.RULE["ridge"]*np.eye(x.shape[1]),xt@y[use]).tolist()
    def support(k):
        return len({s for s,t in zip(seeds,labels) if t[k]})
    return dict(version=policy.VERSION,features=list(policy.NAMES),heads=list(policy.HEADS),
                rules=policy.RULE,weights=solve(),cohorts=cohorts,folds=[solve(c) for c in cohorts],
                comparisons=len(seeds),distinct=len(set(seeds)),saves=support(0),losses=support(1),
                offline=True,deployed=False,verifiedLive=False,deviceInputs=0)


def train(root,plan,mode):
    path = root/"train/verified.json"
    data = read(path)
    require(data["split"]=="train" and data["plan"]==digest(root/"train/frozen.json")
            and data["auditor"]==digest(Path(audit.__file__)) and plan==read(root/"train/frozen.json")
            and [{k:r[k] for k in ("seed","block","cohort")} for r in data["rows"]]==plan["groups"],
            "Unbound training data")
    model = fit(data["rows"])
    model.update(labels=digest(path),trainer=digest(Path(__file__)),policy=digest(Path(policy.__file__)))
    expansion.seal(root/"model.json",model,mode)
    return model


def forecast(root,plan,model,mode):
    """Read the masked previews, pre-battle field templates and quarantine.

    The simulated matches also contain outcomes. No settlement fields are
    read here. ARK_HIDDEN labels are disabled on the development path.
    """
    split = plan["split"]
    require(split in ("train","development"),"Invalid split")
    folder = root/split
    checked = read(folder/"checked.json")
    require(plan==read(folder/"frozen.json") and checked["plan"]==digest(folder/"frozen.json")
            and model==read(root/"model.json"),"Simulation or model changed")
    rows = []
    for g in plan["groups"]:
        obs = audit.observation(folder/str(g["seed"]))
        pick = policy.choose(model,obs) if obs and g["seed"] not in checked["quarantined"] else None
        rows.append(dict(**g,pick=pick))
    out = dict(split=split,plan=checked["plan"],weights=digest(root/"model.json"),
               offline=True,deviceInputs=0,rows=rows)
    expansion.seal(folder/"forecast.json",out,mode)
    print(split,"changes",sum(bool(r["pick"] and r["pick"]["index"]) for r in rows),flush=True)
    return rows


def train_summary(root,model,forecasts,mode):
    rows = read(root/"train/verified.json")["rows"]
    report = dict(n=len(rows),baseline=sum(g["hcl"] for g in rows),
                  main=sum(g["win"] for g in rows),entry=sum(g["hid"] for g in rows),
                  forecast=digest(root/"train/forecast.json"),independent=False,
                  options=model["comparisons"],eligible=model["distinct"],
                  possibleGains=model["saves"],possibleLosses=model["losses"])
    for label in ("index","probe"):
        flips = []
        for row,f in zip(rows,forecasts,strict=True):
            if f["pick"] and f["pick"][label]:
                chosen = row["labels"][f["pick"][label]]
                flips.append(dict(seed=row["seed"],index=chosen["index"],baseline=row["hcl"],
                                  result=chosen["victory"]))
        report[label]=dict(changed=len(flips),gains=sum(x["result"] and not x["baseline"] for x in flips),
                           losses=sum(x["baseline"] and not x["result"] for x in flips),cases=flips)
    expansion.seal(root/"train/summary.json",report,mode)
    print({k:v for k,v in report.items() if not isinstance(v,dict)},flush=True)
    print("In sample",report["index"],flush=True)


def run(source,root,split,mode):
    engine=build(verify=True)
    train_plan=frozen(source,"train",engine)
    model=train(root,train_plan,mode if split=="train" else "verify")
    plan=frozen(source,split,engine)
    require(split=="train" or not {x["seed"] for x in plan["groups"]}.intersection(
        x["seed"] for x in train_plan["groups"]),"Reused training opening")
    forecasts=forecast(root,plan,model,mode)
    if split=="train":
        train_summary(root,model,forecasts,mode)
    return model,plan,forecasts


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("root",type=Path)
    cli.add_argument("split",choices=["train","development"])
    cli.add_argument("--save",action="store_true")
    args=cli.parse_args()
    run(args.source.resolve(),args.root.resolve(),args.split,"launch" if args.save else "verify")
