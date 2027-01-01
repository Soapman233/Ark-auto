"""R12 four-seat tradeoff between refreshing, buying one court core, and ending prep."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_buy_point as points
from ark_buy_point import audit, branch, collect, digest, read, require

TRAIN = "762c75a5ca67d8f02f86935c16bf02c12bfe4c436d24ae6192907382d4719b56"
ARMS = ("refresh","buy","end")


def receipt(row,arm):
    mark = points.mark(row,arm)
    return dict(seed=row["seed"],plan=mark,actions=[3,1 if arm=="buy" else 0],
                original=dict(kind="refresh"),changed=dict(kind="buy",idx=row["slot"]) if arm=="buy" else dict(kind="end"))


def path(out,row,arm):
    return out/arm/str(row["seed"])


def spec_for(src,dst,label,engine,sha):
    spec = read(src/"plan.json")
    spec["args"][:2] = [str(engine),str(dst)]
    spec["settings"].update(SH_PREP_DUMP=str(dst/"boards.jsonl"),
                            ARK_OFFLINE_BRANCH=json.dumps({str(label["seed"]):label["plan"]}))
    spec["engine"] = sha
    return spec


def trial(src,out,row,arm,engine,sha,mode):
    import numpy as np
    s = row["seed"]
    home = src/str(s)
    dst = path(out,row,arm)
    label = receipt(row,arm)
    spec = spec_for(home,dst,label,engine,sha)
    if mode == "launch" or (mode == "resume" and not dst.exists()):
        collect.run(dst,spec)
    audit.match(read(dst/"plan.json"),spec,"Wrong invocation")
    audit.check_log(home,1)
    audit.check_log(dst,1,label)
    bands = spec["settings"]["ECON_COOP_BANDS"].split(",")
    old,x = audit.trajectory(home,[s],bands,np)
    new,y = audit.trajectory(dst,[s],bands,np,plan=label["plan"])
    audit.confirm_prefix(x[s][1],y[s][1],label["plan"])
    audit.check_peers(old,new,old.games,new.games,points.ROUND)
    baseline = branch.team(old.games,s)[1]
    changed = branch.team(new.games,s)[1]
    return s,arm,baseline,changed


def gains(rows,arm):
    def count(k):
        wins = sum(r[arm][k] for r in rows)
        diff = [int(r[arm][k])-int(r["refresh"][k]) for r in rows]
        return dict(wins=wins,gained=diff.count(1),lost=diff.count(-1))
    return {k:count(k) for k in ("win","hid","hcl")}


def run(source,src,out,mode,jobs):
    tasks = points.schedule(source,src,"train")
    pin = points.key(tasks)
    require(len(tasks)==140 and pin==TRAIN,"Not the frozen first refresh list")
    engine,sha = audit.offline_engine()
    frozen = dict(tasks=tasks,key=pin,engine=sha,control=digest(src/"frozen.json"),
                  selector=digest(Path(points.__file__)),script=digest(Path(__file__)),
                  trainingOnly=True,arms=list(ARMS),deviceInputs=0,verifiedLive=False)
    if mode == "launch":
        out.mkdir(parents=True,exist_ok=False)
        branch.save(out/"frozen.json",frozen)
    audit.match(read(out/"frozen.json"),frozen,"Changed training list")
    print("Locked",len(tasks),digest(out/"frozen.json"),flush=True)
    def evaluate(pair):
        return trial(src,out,*pair,engine,sha,mode)
    results = {}
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i,(s,arm,b,c) in enumerate(pool.map(evaluate,[(q,a) for q in tasks for a in ARMS[1:]]),1):
            record = results.setdefault(s,dict(seed=s,refresh=b))
            require(b==record["refresh"] and arm not in record,"Repeated or inconsistent result")
            record[arm] = c
            if i%20==0:
                print(i,flush=True)
    rows = list(results.values())
    require([x["seed"] for x in rows]==[q["seed"] for q in tasks],"Missing seed")
    report = dict(plan=digest(out/"frozen.json"),results=rows,summary={a:gains(rows,a) for a in ARMS})
    if mode!="verify" and not (out/"report.json").exists():
        branch.save(out/"report.json",report)
    audit.match(read(out/"report.json"),report,"Result mismatch")
    print(report["summary"])
    return tasks,rows


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("source","src","out"):
        cli.add_argument(name,type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--launch",action="store_true")
    group.add_argument("--resume",action="store_true",help="Verify existing trials, run only missing directories")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    args = cli.parse_args()
    run(args.source.resolve(),args.src.resolve(),args.out.resolve(),
        "launch" if args.launch else "resume" if args.resume else "verify",args.jobs)
