"""Fit paired gain and loss rates from audited four-seat games. No device actions."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_early_labels as labels
import ark_early_value as policy
from ark_early_labels import audit, early, point, read, replay, require
from ark_early_pairs import branch, digest, expansion


def contrasts(a,b):
    for x in (a,b):
        require(all(type(x[k]) is bool for k in ("win","hid","hcl","pressure","fieldNow"))
                and (x["lastSale"] is None or type(x["lastSale"]) is bool)
                and type(x["steps"]) is int and x["steps"]>0,"Bad label")
    changes = dict(gain=int(b["hcl"] and not a["hcl"]),loss=int(a["hcl"] and not b["hcl"]))
    for k in policy.TARGETS[2:]:
        changes[k] = b[k]-a[k] if None not in (a[k],b[k]) else None
    return changes


def stats(data,arm,skip):
    cells = {}
    for row in data:
        if row["team"]==skip:
            continue
        results = row["results"]
        change = contrasts(results["refresh"],results[arm])
        for key in policy.groups(row["obs"]):
            table = cells.setdefault(key,{})
            for k,v in change.items():
                cell = table.setdefault(k,[0,0])
                if v is not None:
                    cell[0] += v
                    cell[1] += 1
    return cells


def fit(data):
    teams = list(branch.ref.COHORTS)
    require(len(teams)==5 and set(teams)=={r["team"] for r in data}
            and len(data)==len({r["seed"] for r in data}),"Missing roster or repeated opening")
    heads = {a:[stats(data,a,skip) for skip in [None,*teams]] for a in policy.ARMS}
    return dict(version=policy.VERSION,heads=heads,rule=policy.RULE,teams=teams,offline=True,
                deployment=False,verifiedLive=False,deviceInputs=0)


def sources(batch):
    scripts = [Path(m.__file__) for m in (policy,point,early,replay,labels,labels.retain)]+[Path(__file__)]
    return dict(reports=[digest(batch/p/"report.json") for p in ("pairs","retain-early")],
                code={p.name:digest(p) for p in scripts},labels=digest(batch/"early-labels.json"))


def train(source,prior,root,batch,jobs,mode):
    tasks,folders,comparisons = early.run(source,prior,root,batch/"pairs","verify",jobs)
    held = replay.run(source,prior,root,batch,"verify",jobs)
    def one(arg):
        q,r,h = arg
        result = labels.example(folders[q["seed"]],batch/"pairs",q,r,h)
        return dict(seed=q["seed"],team=q["cohort"],obs=policy.observation(q),results=result)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        data = list(pool.map(one,zip(tasks,comparisons,held,strict=True)))
    expansion.seal(batch/"early-labels.json",data,mode)
    model = dict(fit(data),sources=sources(batch))
    expansion.seal(batch/"early-model.json",model,mode)
    arms = {}
    for arm in ("refresh",*policy.ARMS):
        rows = [r["results"][arm] for r in data]
        totals = {k:sum(r[k] for r in rows) for k in
                  ("win","hid","hcl","steps","sales","pressure","fieldNow","through","blocks")}
        for key in ("field","lastSale"):
            totals[key] = dict(yes=sum(r[key] is True for r in rows),unknown=sum(r[key] is None for r in rows))
        totals["paired"] = stats(data,arm,None)["all"]
        arms[arm] = totals
    decisions = dict(Counter(policy.choose(model,r["obs"])["arm"] for r in data))
    summary = dict(n=len(data),cases=decisions,arms=arms,offline=True,independent=False)
    expansion.seal(batch/"early-training.json",summary,mode)
    print(len(data),decisions,flush=True)
    return summary


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("source","prior","root","batch"):
        cli.add_argument(name,type=Path)
    cli.add_argument("--save",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    args = cli.parse_args()
    train(args.source.resolve(),args.prior.resolve(),args.root.resolve(),args.batch.resolve(),
          args.jobs,"launch" if args.save else "verify")
