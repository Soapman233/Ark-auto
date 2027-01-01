"""Freeze bids before any development branches and score every original opening."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_early_fit as fit
from ark_early_fit import audit, branch, digest, early, expansion, labels, point, policy, read, replay, require
from ark_swap_review import paired

ARMS = (*point.ARMS,"retain","learned")


def forecast(source,prior,root,batch):
    model = read(batch/"early-model.json")
    data = read(batch/"early-labels.json")
    audit.match(model,dict(fit.fit(data),sources=fit.sources(batch)),"Changed training artifact")
    train,seen = point.plans(source,prior,root,"train")
    require(point.key(train)==early.PIN and [q["seed"] for q in train]==[r["seed"] for r in data],
            "Unexpected training rows")
    tasks,folders = point.plans(source,prior,root,"development")
    require(set(seen).isdisjoint(folders),"Overlapping development games")
    picks = [policy.choose(model,policy.observation(q)) for q in tasks]
    frozen = dict(tasks=tasks,picks=picks,openings=list(folders),weights=digest(batch/"early-model.json"),
                  code=digest(Path(__file__)),control=digest(prior/"development"/"frozen.json"),
                  primary="hcl",unit="opening",arms=list(ARMS),independent=False,verifiedLive=False,
                  deviceInputs=0,engine=audit.offline_engine()[1],retention=digest(replay.builder.build(verify=True)))
    return frozen,folders


def score(cases,controls,arm):
    changed = 0
    chosen,signals = {},[]
    for row in cases:
        s = row["seed"]
        selected = row["selected"] if arm=="learned" else arm
        require(s in controls and s not in chosen and all(row["arms"]["refresh"][k]==v
                for k,v in controls[s].items()),"Repeated case or inconsistent control")
        result = chosen[s] = row["arms"][selected]
        changed += selected!="refresh"
        if arm!="visible":
            signals.append(result)
    def metric(k):
        return paired([x[k] for x in controls.values()],[chosen.get(s,x)[k] for s,x in controls.items()])
    counts = {}
    if signals:
        for k in ("steps","sales","pressure","fieldNow","blocks"):
            counts[k] = sum(x[k] for x in signals)
        for k in ("lastSale","field"):
            counts[k] = dict(yes=sum(x[k] is True for x in signals),unknown=sum(x[k] is None for x in signals))
        counts["r14"] = dict(Counter(str(x["cores"]) for x in signals))
    return dict(n=len(controls),eligible=len(chosen),changed=changed,eligibleSignals=counts,
                **{k:metric(k) for k in ("win","hid","hcl")})


def run(source,prior,root,batch,mode,jobs):
    frozen,folders = forecast(source,prior,root,batch)
    out = batch/"development"
    if mode=="launch":
        out.mkdir(parents=True,exist_ok=False)
    expansion.seal(out/"forecast.json",frozen,mode)
    controls = {}
    for s,src in folders.items():
        audit.check_log(src,1)
        controls[s] = branch.team(read(src/"games.json")["games"],s)[1]
    tasks = frozen["tasks"]
    print("Frozen choices",Counter(d["arm"] for d in frozen["picks"]),flush=True)
    exe,sha = audit.offline_engine()
    keep = replay.builder.build(verify=True)
    require(sha==frozen["engine"] and digest(keep)==frozen["retention"],"Engine drift")
    comparisons = early.replay(tasks,folders,out,exe,sha,mode,jobs)
    def one(arg):
        q,pair,pick = arg
        s = q["seed"]
        src,dst = folders[s],out/str(s)
        task = replay.task(q)
        spec = replay.retain.invocation(src,dst,keep,frozen["retention"],task)
        if mode=="launch" or (mode=="resume" and not dst.exists()):
            early.collect.run(dst,spec)
        audit.match(read(dst/"plan.json"),spec,"Changed development retention")
        trial = replay.retain.verify(task,out/early.bound(q,"buy"),dst,src)
        arms = labels.example(src,out,q,pair,trial)
        arms["visible"] = pair["visible"]
        return dict(seed=s,selected=pick["arm"],arms=arms)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        cases = list(pool.map(one,zip(tasks,comparisons,frozen["picks"],strict=True)))
    report = {arm:score(cases,controls,arm) for arm in ARMS}
    expansion.seal(out/"cases.json",cases,mode)
    expansion.seal(out/"report.json",report,mode)
    print(report["learned"])
    return report


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("source","prior","root","batch"):
        cli.add_argument(name,type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--launch",action="store_true")
    group.add_argument("--resume",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    args = cli.parse_args()
    run(args.source.resolve(),args.prior.resolve(),args.root.resolve(),args.batch.resolve(),
        "launch" if args.launch else "resume" if args.resume else "verify",args.jobs)
