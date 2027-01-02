"""Register and replay one legal withdrawal of the exact card that would have been sold."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_bench_point as point
import ark_sale_build as engine
import ark_reoffer_collect as previous
import ark_level_replay as dev
from ark_reoffer_collect import guard, stock, replay, require, digest, read, seal, MATCH
from ark_hold_audit import receipts
from ark_fund_trial import CONTROL

TRAIN = "90c960ed2c38e87a06f0acbc7bce1e145c640bb0f163d0afac06524c51a838ba"
SOURCES = {"train":previous.SOURCE,"development":dev.ROOT+"/control"}
ROOTS = {"train":"assessment163/bench","development":"assessment164/bench"}
FLAGS = {"train":previous.FLAGS,"development":dev.FLAGS}
KEYS = ("step","round","count","expected","alternative")


def control(base,split):
    batch = base/"assessment142"
    exe,template = stock.audit.source(base/"assessment134",batch,split)
    if split=="train":
        data = read(batch/"train/verified.json",stock.TRAIN)
        require(data["split"]=="train" and data["plan"]==stock.audit.PINS["train"]
                and not data["quarantined"] and len(data["rows"])==1200,"Wrong training set")
    else:
        template = read(base/SOURCES[split]/"frozen.json",dev.PLAN)
        data = read(base/dev.ROOT/"verified.json",CONTROL)
        train = read(batch/"train/verified.json",stock.TRAIN)
        require(data["plan"]==dev.PLAN and len(data["rows"])==500 and all(data[k] is v for k,v in dev.FLAGS.items())
                and not {r["seed"] for r in train["rows"]}.intersection(r["seed"] for r in data["rows"]),
                "Unexpected development control")
    require(template["teacher"]=="unmasked-0.4.0" and template["split"]==split,"Wrong teacher")
    return exe,template,data["rows"]


def register(base,split):
    exe,template,rows = control(base,split)
    actor = engine.build(verify=True)
    ledger = read(base/previous.ROOT/"verified.json",TRAIN) if split=="train" else None
    reuse = {r["seed"]:r["original"]["log"] for r in ledger["rows"]} if ledger else {}
    tasks = []
    cores = replay.shield.families()
    for g,row in zip(template["groups"],rows,strict=True):
        src = base/SOURCES[split]/str(g["seed"])
        require(not row["fallback"] and all(row[k]==g[k] for k in ("seed","cohort")),"Changed start")
        MATCH(guard.read(src/"plan.json"),stock.audit.invocation(exe,src,template,g),"Changed control")
        pick = point.first(src,cores)
        if pick:
            tasks.append(dict(**g,**pick,reuse=reuse.get(g["seed"])))
    require(len({t["seed"] for t in tasks})==len(tasks)>0,"Non-unique opening")
    files = (Path(__file__),Path(point.__file__),Path(engine.__file__),Path(guard.pairs.__file__),
             Path(previous.__file__),Path(stock.__file__),Path(guard.collect.__file__))
    return dict(**FLAGS[split],split=split,actor=digest(actor),openings=len(rows),tasks=tasks,
                control=stock.TRAIN if split=="train" else CONTROL,features=list(point.FEATURES),
                scripts={p.name:digest(p) for p in files},arms=["original","bench"],
                selection="first R7-14 proposed on-board last-copy sale with same-card bench candidate",
                veto="retain original for unresolved offers or actual overflow",
                fallback="report and exclude pair from fitting",primary="hcl"),actor


def location(base,split,q,side):
    if q["reuse"] and side=="original":
        require(split=="train","Foreign training receipt")
        return base/previous.ROOT/side/str(q["seed"])
    return base/ROOTS[split]/side/str(q["seed"])


def change(q,uid):
    require(type(uid) is int and uid>0,"Unbound card")
    return dict(seed=q["seed"],plan={k:q[k] for k in KEYS},actions=[2,7],
                original=dict(kind="sell",uid=uid),changed=dict(kind="bench",uid=uid))


@lru_cache(maxsize=1)
def previous_actor():
    exe = previous.engine.build(verify=True)
    return exe,digest(exe)


def visit(base,plan,actor,q,mode,uid=None):
    split = plan["split"]
    seed = q["seed"]
    home = base/SOURCES[split]/str(seed)
    dst = location(base,split,q,"original" if uid is None else "bench")
    label = None if uid is None else change(q,uid)
    if q["reuse"] and label is None:
        require(digest(dst/"engine.log")==q["reuse"] and not replay.shield.retain.raw(dst,b"ARK_SERIES "),
                "Changed original receipt")
        prior,sha = previous_actor()
        spec = previous.launch_spec(home,dst,seed,prior,sha,[])
    else:
        spec = guard.pairs.spec_for(home,dst,label or dict(seed=seed,plan=None),actor,plan["actor"])
        cfg = spec["settings"]
        require(cfg.pop("ARK_SCOUT")==("labels" if split=="train" else "observe")
                and [k for k in cfg if k.startswith("ARK_")]==["ARK_OFFLINE_BRANCH"]
                and spec["args"][2:5]==["policy","1",str(seed)],"Foreign settings")
        if label is None:
            cfg["ARK_OFFLINE_BRANCH"] = "{}"
        if mode=="launch" or mode=="resume" and not dst.exists():
            guard.collect.run(dst,spec)
    MATCH(guard.read(dst/"plan.json"),spec,"Wrong launch")
    fallback = stock.check_launch(dst,label)
    holds,ops,finish = receipts(dst,seed)
    a,b = ops[q["step"]]
    original = json.loads(a["act"])
    require(not holds and b["ok"] and a["round"]==q["round"] and a["gold"]==q["x"][2]
            and a["room"]==q["x"][3] and (original==label["changed"] if label else original["kind"]=="sell")
            and [original["uid"],q["code"],1] in a["cards"],"Wrong controlled action")
    return dst,fallback,ops,finish


def collect(base,split,mode,jobs):
    root = base/ROOTS[split]
    plan,actor = register(base,split)
    if mode=="launch":
        root.mkdir(parents=True,exist_ok=False)
    pin = seal(root/"frozen.json",plan,mode=="launch")
    print(pin,len(plan["tasks"]),sum(bool(q["reuse"]) for q in plan["tasks"]),flush=True)
    def run(q):
        try:
            _,n,ops,_ = visit(base,plan,actor,q,mode)
            a = ops[q["step"]][0]
            uid = json.loads(a["act"])["uid"]
            veto = previous.blocked(a)
            fallback = dict(original=n)
            if not veto:
                _,fallback["bench"],_,_ = visit(base,plan,actor,q,mode,uid)
            return dict(seed=q["seed"],uid=uid,veto=veto,fallback=fallback)
        except Exception as exc:
            raise ValueError(f"Invalid opening {q['seed']}") from exc
    results = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(run,plan["tasks"]):
            results.append(row)
            if len(results)%20==0:
                print(len(results),flush=True)
    path = root/"complete.json"
    print(seal(path,dict(plan=pin,rows=results),mode!="verify" and not path.exists()))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("split",choices=SOURCES)
    cli.add_argument("mode",choices=("launch","resume","verify"))
    cli.add_argument("--jobs",type=int,choices=range(1,11),default=8)
    args = cli.parse_args()
    collect(args.base.resolve(),args.split,args.mode,args.jobs)
