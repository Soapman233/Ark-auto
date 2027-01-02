"""Pair the original continuation and a single immediate purchase after the same sale."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_merge_point as point
from ark_sale_collect import FLAGS, engine, stock, guard, digest, read, require, seal, receipts
from ark_policy import KINDS

SIDES = ("original","merge")
MATCH = guard.audit.match


def register(base):
    batch = base/"assessment142"
    exe,schedule = stock.audit.source(base/"assessment134",batch,"train")
    train = read(batch/"train/verified.json",stock.TRAIN)
    require(train["split"]=="train" and train["plan"]==stock.audit.PINS["train"] and
            not train["quarantined"] and len(schedule["groups"])==1200,"Unexpected training archive")
    cores = {i for f in stock.families() for i in f}
    tasks = []
    for g,row in zip(schedule["groups"],train["rows"],strict=True):
        home = batch/"train"/str(g["seed"])
        require(not row["fallback"] and all(row[k]==v for k,v in g.items()),"Wrong control")
        MATCH(guard.read(home/"plan.json"),stock.audit.invocation(exe,home,schedule,g),"Wrong source")
        q = point.first(home,cores)
        if q:
            tasks.append(dict(**g,**q))
    require(len(tasks)==len({q["seed"] for q in tasks})==461,"Selection drift")
    actor = engine.build(verify=True)
    files = (Path(__file__),Path(point.__file__),Path(engine.__file__),Path(stock.__file__),
             Path(guard.pairs.__file__),Path(guard.collect.__file__))
    return dict(**FLAGS, openings=1200, tasks=tasks, actor=digest(actor), control=schedule["engine"],
                training=stock.TRAIN, scripts={f.name:digest(f) for f in files}, arms=list(SIDES),
                features=list(point.FEATURES), absent="unchanged", fallback="exclude entire pair, report it",
                choice="first immediate post-sale merge instead of nonmerge buy, sell, level, refresh or end"),actor


def mark(q):
    return {k:q[k] for k in ("round","step","expected","alternative","count")}


def spec(home,dst,q,side,actor,sha):
    require(side in SIDES,"Unknown continuation")
    launch = guard.pairs.spec_for(home,dst,dict(seed=q["seed"],plan=mark(q)),actor,sha)
    cfg = launch["settings"]
    require(cfg.pop("ARK_SCOUT")=="labels" and launch["args"][2:5]==["policy","1",str(q["seed"])]
            and [k for k in cfg if k.startswith("ARK_")]==["ARK_OFFLINE_BRANCH"],"Unexpected override")
    if side=="original":
        cfg["ARK_OFFLINE_BRANCH"]="{}"
    return launch


def action(folder,q,side):
    holds,ops,finish = receipts(folder,q["seed"])
    a,b = ops[q["step"]-1]
    c,d = ops[q["step"]]
    sold,act = json.loads(a["act"]),json.loads(c["act"])
    require(not holds and a["round"]==c["round"]==q["round"] and b["ok"] is d["ok"] is True
            and sold["kind"]=="sell" and b["sold"]==a["sold"]+1
            and any(u==sold["uid"] and code==q["sold"] for u,code,z in a["cards"])
            and not any(u==sold["uid"] for u,code,z in b["cards"])
            and all(b[k]==c[k] for k in ("cards","gold","room","offers","overflow","sold"))
            and c["gold"]==q["x"][2] and c["room"]==q["x"][3] and b["gold"]-a["gold"]==q["x"][7],
            "Sale not confirmed before the next decision")
    if side=="original":
        require(act["kind"]==KINDS[q["kind"]],"Wrong baseline choice")
    else:
        MATCH(act,dict(kind="buy",idx=q["slot"]),"Wrong merge choice")
    return act,ops,finish


def label(q,original):
    return dict(seed=q["seed"],plan=mark(q),actions=[q["kind"],1],
                original=original,changed=dict(kind="buy",idx=q["slot"]))


def run(base,mode,jobs):
    root = base/"assessment153/merge"
    plan,actor = register(base)
    if mode=="launch":
        root.mkdir(parents=True,exist_ok=False)
    pin = seal(root/"frozen.json",plan,mode=="launch")
    print("plan",pin,len(plan["tasks"]),Counter(v["kind"] for v in plan["tasks"]),flush=True)
    def one(q):
        home = base/"assessment142/train"/str(q["seed"])
        fallback = []
        for side in SIDES:
            dst = root/side/str(q["seed"])
            launch = spec(home,dst,q,side,actor,plan["actor"])
            if mode=="launch" or mode=="resume" and not dst.exists():
                guard.collect.run(dst,launch)
            MATCH(guard.read(dst/"plan.json"),launch,"Changed run")
            act,_,_ = action(dst,q,side)
            if side=="original":
                original = act
            if stock.check_launch(dst,None if side=="original" else label(q,original)):
                fallback.append(side)
        return dict(seed=q["seed"],fallback=fallback)
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(one,plan["tasks"]):
            rows.append(row)
            if len(rows)%20==0:
                print(len(rows),flush=True)
    done = root/"complete.json"
    print(seal(done,dict(plan=pin,rows=rows),mode!="verify" and not done.exists()))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("mode",choices=("launch","resume","verify"))
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=5)
    args=cli.parse_args()
    run(args.base.resolve(),args.mode,args.jobs)
