"""Fit and register one score per full continuation before measuring development results."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_guard_data as data
import ark_guard_value as value
from ark_guard_data import audit, digest, expansion, read, require, run


def effects(a,b):
    for v in (a,b):
        require(all(type(v[k]) is bool for k in ("win","hid","hcl","nextSeat","r14"))
                and type(v["totalSteps"]) is int and v["totalSteps"]>=0,"Invalid outcomes")
    return [int(b["hcl"] and not a["hcl"]),int(a["hcl"] and not b["hcl"]),
            b["win"]-a["win"],b["hid"]-a["hid"],b["nextSeat"]-a["nextSeat"],b["r14"]-a["r14"],
            int(len(b["lateSales"])>len(a["lateSales"])),int(b["heldSales"]>a["heldSales"]),
            (b["cores14"] or 0)-(a["cores14"] or 0),b["totalSteps"]-a["totalSteps"]]


def fit(dataset):
    import numpy as np
    rows = dataset["rows"]
    teams = list(data.point.controls.branch.ref.COHORTS)
    require(dataset["split"]=="train" and dataset["independent"] is False and
            len(set(r["q"]["seed"] for r in rows))==len(rows) and
            set(r["q"]["cohort"] for r in rows)==set(teams) and len(teams)==5
            and all(set(r["outcomes"])==set(value.ARMS) for r in rows),"Incomplete or duplicate rows")
    x = np.array([value.features(r["q"]) for r in rows],dtype=float)
    require(x.shape==(len(rows),len(value.FEATURES)),"Feature mismatch")
    result = dict(version=value.VERSION,offline=True,verifiedLive=False,deployed=False,teams=teams,
                  rule=value.RULE,features=list(value.FEATURES),targets=list(value.TARGETS),heads={})
    for arm in value.ARMS[1:]:
        y = np.array([effects(r["outcomes"]["refresh"],r["outcomes"][arm]) for r in rows],dtype=float)
        require(np.isfinite(x).all() and np.isfinite(y).all() and
                y.shape==(len(rows),len(value.TARGETS)),"Training matrix invalid")
        def solve(skip):
            use = np.array([r["q"]["cohort"]!=skip for r in rows])
            z = x[use]
            return np.linalg.solve(z.T@z+value.RULE["ridge"]*np.eye(z.shape[1]),z.T@y[use]).tolist()
        result["heads"][arm] = dict(support=len(rows),saves=int(y[:,0].sum()),losses=int(y[:,1].sum()),
                                     w=solve(None),folds=[solve(t) for t in teams])
    return result


def register(source,batch,mode):
    archive = read(batch/"verified.json")
    require(archive["plans"]["pairs"]==digest(batch/"pairs/frozen.json"),"Changed purchase plan")
    audit.match([r["q"] for r in archive["rows"]],read(batch/"pairs/frozen.json")["tasks"],
                "Changed training roster")
    model = dict(fit(archive),data=digest(batch/"verified.json"),
        sources={p.name:digest(p) for p in (Path(__file__),Path(value.__file__),Path(data.__file__))})
    expansion.seal(batch/"model.json",model,mode)
    plan,_ = run.prepare(source,batch,"development")
    train = {g["seed"] for g in read(batch/"pairs/frozen.json")["openings"]}
    require(train.isdisjoint(g["seed"] for g in plan["openings"]),"Overlap")
    predictions = [dict(seed=q["seed"],**value.choose(model,q)) for q in plan["tasks"]]
    result = dict(control=plan,forecast=predictions,primary="hcl",independent=False,
                  arms=list(value.ARMS),weights=digest(batch/"model.json"),deviceInputs=0,verifiedLive=False)
    expansion.seal(batch/"forecast.json",result,mode)
    print(Counter(p["plan"] for p in predictions))
    return result


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("batch",type=Path)
    cli.add_argument("--save",action="store_true")
    a = cli.parse_args()
    register(a.source.resolve(),a.batch.resolve(),"launch" if a.save else "verify")
