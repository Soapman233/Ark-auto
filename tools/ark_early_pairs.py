"""Replay distinct early economy choices with all other simulated actions left greedy."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_early_point as point
from ark_early_point import audit, branch, collect, digest, expansion, pairs, read, require

PIN = "ad8e084b3100ef4746e9b4ceec89d9fe535f688cf49ee752b9b2eb38ee307e28"


def options(q):
    return sorted({point.pick(q,arm) for arm in point.ARMS[1:]})


def bound(q,arm):
    return f'{q["seed"]}-{point.pick(q,arm)}'


def evaluate(src,out,q,index,exe,sha,mode):
    import numpy as np
    seed = q["seed"]
    dst = out/f"{seed}-{index}"
    label = point.label(q,index)
    spec = pairs.spec_for(src,dst,label,exe,sha)
    if mode=="launch" or (mode=="resume" and not dst.exists()):
        collect.run(dst,spec)
    audit.match(read(dst/"plan.json"),spec,"Different replay arguments")
    audit.check_log(src,1)
    audit.check_log(dst,1,label)
    bands = spec["settings"]["ECON_COOP_BANDS"].split(",")
    old,base = audit.trajectory(src,[seed],bands,np)
    new,trial = audit.trajectory(dst,[seed],bands,np,plan=label["plan"])
    audit.confirm_prefix(base[seed][1],trial[seed][1],label["plan"])
    audit.check_peers(old,new,old.games,new.games,q["round"])
    return dict(seed=seed,index=index,baseline=branch.team(old.games,seed)[1],
                alternative=branch.team(new.games,seed)[1])


def combine(tasks,rows):
    table = {}
    for r in rows:
        seed = r["seed"]
        item = table.setdefault(seed,dict(refresh=r["baseline"]))
        require(item["refresh"]==r["baseline"] and r["index"] not in item,"Conflicting result")
        item[r["index"]] = r["alternative"]
    comparisons = []
    for q in tasks:
        item = table.pop(q["seed"])
        require(set(item)==set(options(q))|{"refresh"},"Incomplete alternatives")
        row = dict(seed=q["seed"],refresh=item["refresh"])
        for arm in point.ARMS[1:]:
            row[arm] = item[point.pick(q,arm)]
        comparisons.append(row)
    require(not table and len(comparisons)==len(tasks),"Wrong observations")
    return comparisons


def replay(tasks,folders,out,exe,sha,mode,jobs):
    todo = [(q,i) for q in tasks for i in options(q)]
    print(len(tasks),"openings",len(todo),"changes",flush=True)
    def call(pair):
        q,index = pair
        return evaluate(folders[q["seed"]],out,q,index,exe,sha,mode)
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i,r in enumerate(pool.map(call,todo),1):
            rows.append(r)
            if i%40==0:
                print("Checked",i,flush=True)
    return combine(tasks,rows)


def run(source,prior,root,out,mode,jobs):
    tasks,folders = point.plans(source,prior,root,"train")
    require(point.key(tasks)==PIN and len(tasks)==232,"Changed first opportunity list")
    exe,sha = audit.offline_engine()
    plan = dict(tasks=tasks,policy=list(point.ARMS),openings=len(folders),pin=PIN,engine=sha,
                controls=[digest(p/"frozen.json") for p in (prior/"train",root/"extra")],
                code={p.name:digest(p) for p in (Path(__file__),Path(point.__file__),Path(pairs.__file__))},
                trainingOnly=True,deviceInputs=0,verifiedLive=False)
    if mode=="launch":
        out.mkdir(parents=True,exist_ok=False)
    expansion.seal(out/"frozen.json",plan,mode)
    rows = replay(tasks,folders,out,exe,sha,mode,jobs)
    summary = {a:pairs.gains(rows,a) for a in point.ARMS}
    report = dict(plan=digest(out/"frozen.json"),summary=summary,results=rows)
    expansion.seal(out/"report.json",report,mode)
    print(summary)
    return tasks,folders,rows


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("source","prior","root","out"):
        cli.add_argument(name,type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--launch",action="store_true")
    group.add_argument("--resume",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    args = cli.parse_args()
    run(args.source.resolve(),args.prior.resolve(),args.root.resolve(),args.out.resolve(),
        "launch" if args.launch else "resume" if args.resume else "verify",args.jobs)
