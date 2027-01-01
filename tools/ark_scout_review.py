"""Re-run selected masked plans through the complete four-seat simulator."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_scout_fit as fit
from ark_scout_audit import case, collect, verify
from ark_scout_collect import audit, digest, expansion, read, require
from ark_swap_review import paired


def schedule(rows,forecasts,split):
    """Reproduce only precommitted calls, plus changed labels on training games."""
    tasks = []
    for row,pred in zip(rows,forecasts,strict=True):
        require(row["seed"]==pred["seed"] and row["cohort"]==pred["cohort"],"Opening mismatch")
        use = set()
        if pred["pick"]:
            for key in ("index","probe"):
                use.add(pred["pick"][key])
        if split=="train":
            use.update(i for i,x in enumerate(row.get("labels",[])) if x["victory"]!=row["hcl"])
        for i in sorted(use-{0}):
            tasks.append(dict(group={k:row[k] for k in ("seed","cohort","block")},index=i))
    return tasks


def summarize(rows,forecasts,results,key):
    out = []
    for r,p in zip(rows,forecasts,strict=True):
        i = p["pick"][key] if p["pick"] else 0
        q = results[(r["seed"],i)] if i else r
        require(q["win"] is r["win"] and q["hid"] is r["hid"],"Earlier round changed")
        out.append(q)
    def aggregate(positions):
        return paired([rows[j]["hcl"] for j in positions],[out[j]["hcl"] for j in positions])
    costs = sorted(r["us"]/1000. for r in rows if "us" in r)
    def bench(values):
        return dict(n=len(values),p50=values[ceil(.50*len(values))-1],p95=values[ceil(.95*len(values))-1],
                    maximum=values[-1]) if values else None
    changes = []
    for r,q,p in zip(rows,out,forecasts,strict=True):
        if q is not r:
            ix = p["pick"][key]
            opt=r["observation"]["options"][ix]
            changes.append(dict(seed=r["seed"],index=ix,kind=opt["kind"],moved=opt["moved"],
                                before=r["hcl"],after=q["hcl"],progress=[r["hc"],q["hc"]]))
    return dict(overall=aggregate(range(len(rows))),main=sum(q["win"] for q in out),
                entry=sum(q["hid"] for q in out),changes=changes,probesMs=bench(costs),
                searchMs=bench(sorted(r["us"]/1000. for r in rows
                                      if len(r.get("observation",{}).get("options",[]))>1)),
                byTeam={c:aggregate([i for i,r in enumerate(rows) if r["cohort"]==c])
                        for c in sorted({r["cohort"] for r in rows})})


def run(source,root,split,mode,jobs,previous=None):
    _,plan,forecasts=fit.run(source,root,split,"verify")
    engine=collect.build(verify=True)
    folder=root/split
    rows=verify(source,root,split,"verify",jobs,previous)
    for row,guess in zip(rows,forecasts,strict=True):
        expected = fit.policy.choose(read(root/"model.json"),row["observation"]) if (
            not row["fallback"] and row.get("observation")) else None
        audit.match(guess["pick"],expected,"Decision drift")
    tasks=schedule(rows,forecasts,split)
    out=folder/"replay"
    if mode=="launch":
        out.mkdir(exist_ok=False)
    expansion.seal(out/"tasks.json",dict(weights=digest(root/"model.json"),
        forecast=digest(folder/"forecast.json"),verified=digest(folder/"verified.json"),tasks=tasks),mode)
    def one(t):
        g,i=t["group"],t["index"]
        home=out/(str(g["seed"])+"-"+str(i))
        require(not collect.play(engine,home,plan,g,mode,i),"Layout fallback on intervention")
        return case(home,engine,plan,g,prior=folder/str(g["seed"]),action=i)
    results={}
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for n,(t,row) in enumerate(zip(tasks,pool.map(one,tasks),strict=True),1):
            results[(row["seed"],t["index"])]=row
            print("verified",n,"/",len(tasks),row["seed"],t["index"],row["hcl"],flush=True)
    report=dict(split=split,offline=True,deviceInputs=0,verifiedLive=False,independent=False,
                taskList=digest(out/"tasks.json"),replayed=len(tasks),deployed=False,
                quarantined=[x["seed"] for x in rows if x["fallback"]],
                learned=summarize(rows,forecasts,results,"index"),probe=summarize(rows,forecasts,results,"probe"))
    expansion.seal(out/"report.json",report,mode)
    for k in ("learned","probe"):
        print(k,report[k]["overall"],"changed",len(report[k]["changes"]),flush=True)


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("root",type=Path)
    cli.add_argument("split",choices=collect.SPLITS)
    cli.add_argument("--previous",type=Path)
    modes=cli.add_mutually_exclusive_group()
    modes.add_argument("--launch",action="store_true")
    modes.add_argument("--resume",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=4)
    args=cli.parse_args()
    run(args.source.resolve(),args.root.resolve(),args.split,
        "launch" if args.launch else "resume" if args.resume else "verify",args.jobs,
        args.previous.resolve() if args.previous else None)
