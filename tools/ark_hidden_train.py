"""Train on paired outcomes of final layout choices. Score every assigned opening."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_hidden_audit import branch, collect, differential, digest, read, require, verify
import ark_hidden_policy as policy
import ark_hidden_features as features

RIDGE = 8.


def samples(cases):
    for case in cases:
        opts = case.get("outcomes")
        if not opts:
            continue
        row=case["decision"]
        base=opts[row["expected"]]
        for j,o in enumerate(opts):
            if j==row["expected"]:
                continue
            y=[int(o["victory"])-int(base["victory"]),o["share"]-base["share"],
               (base["seconds"]-o["seconds"])/60 if o["victory"] and base["victory"] else None]
            yield case["cohort"],policy.inputs(row,j),y,1/(len(opts)-1)


def fit(cases):
    import numpy as np
    cohorts=list(branch.ref.COHORTS)
    c,x,y,w=zip(*samples(cases))
    keys=list(x[0])
    require(set(c)==set(cohorts) and all(list(v)==keys for v in x),"Missing roster or feature")
    design=np.array([list(v.values()) for v in x])
    labels=np.array(y,dtype=float)
    weights=np.array(w)
    def solve(omit=None):
        heads=[]
        for j in range(len(policy.HEADS)):
            keep=(np.array(c)!=omit)&np.isfinite(labels[:,j])
            x0=design[keep]
            xt=x0.T*weights[keep]
            heads.append(np.linalg.solve(xt@x0+RIDGE*np.eye(len(keys)),xt@labels[keep,j]))
        return np.stack(heads,axis=1).tolist()
    # A win requires a changed outcome in an independent opening. The number
    # of interchangeable layouts from the same opening is not a sample count.
    return dict(version=policy.VERSION,heads=policy.HEADS,keys=keys,weights=solve(),ridge=RIDGE,
                folds=[solve(k) for k in cohorts],cohorts=cohorts,
                winningOpenings=sum(bool(differential(g)) and not g["hcl"] for g in cases),
                offline=True,deployed=False,verifiedLive=False,deviceInputs=0)


def report(cases,model):
    results=Counter()
    changes=[]
    for case in cases:
        results.update(openings=1,main=int(case["win"]),entry=int(case["hid"]),baseline=int(case["hcl"]),
                       quarantined=int(bool(case["fallback"])),handSkips=case["skipped"])
        if "decision" not in case:
            for key in ("raw","cautious","ceiling"):
                results[key]+=int(case["hcl"])
            continue
        # Ranking sees the pre-decision record only. Never feed fork labels,
        # final board coordinates or the future game log to the selector.
        choice=policy.rank(model,case["decision"])
        opts=case["outcomes"]
        results.update(decisions=1,options=len(opts),alternatives=len(opts)-1,
                       ceiling=int(any(o["victory"] for o in opts)),flips=int(bool(differential(case))))
        for arm in ("raw","cautious"):
            outcome=opts[choice[arm]]
            results[arm]+=int(outcome["victory"])
            results[arm+"Changed"]+=int(choice[arm]!=choice["base"])
            results[arm+"Won"]+=int(outcome["victory"] and not case["hcl"])
            results[arm+"Lost"]+=int(case["hcl"] and not outcome["victory"])
        if differential(case):
            changes.append(dict(seed=case["seed"],cohort=case["cohort"],original=choice["base"],
                                raw=choice["raw"],cautious=choice["cautious"],wins=[o["victory"] for o in opts]))
    return dict(totals=dict(results),differential=changes,offline=True,deviceInputs=0,
                independentBenchmark=False,verifiedLive=False,trainingOnly=True)


def provenance(root):
    return dict(plan=digest(root/"frozen.json"),features=digest(Path(features.__file__)),
                policy=digest(Path(policy.__file__)),trainer=digest(Path(__file__)))


def main():
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("root",type=Path)
    cli.add_argument("split",choices=collect.SPLITS)
    cli.add_argument("--launch",action="store_true")
    args=cli.parse_args()
    root=args.root.resolve()
    target=root/"layout-model.json"
    split=args.split
    if split=="development":
        model=read(target)
        require(model["source"]==provenance(root/"train") and
                digest(target)==read(root/"train-report.json")["model"],"Model or input changed")
    cases=verify(args.source.resolve(),root/split,split,root/(split+"-recheck"),args.launch)
    if split=="train":
        model=dict(fit(cases),source=provenance(root/"train"))
        require(not target.exists(),"Training artifact already exists")
        branch.save(target,model)
    out=dict(report(cases,model),split=split,model=digest(target),plan=digest(root/split/"frozen.json"))
    branch.save(root/(split+"-report.json"),out)
    print(out["totals"],flush=True)


if __name__=="__main__":
    main()
