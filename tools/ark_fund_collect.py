"""Compare a fully funded upgrade and immediate merge to both frozen four-seat continuations."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from time import monotonic

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_fund_build as engine
import ark_fund_point as point
import ark_level_audit as prior
from ark_level_audit import FLAGS, MATCH, digest, guard, read, require, seal, stock, replay

TRAIN = "912c38ec16250141634046324b05d20cc05ca01f7747c7588fd8193ef11043f6"
ROOT = "assessment157/fund"


def excluded():
    families = replay.formation.catalog()[2]
    cores = replay.shield.families()
    # The adapter rejects every elite by its own token before considering a sale.
    normal = sorted({families[k][0] for k in (*cores,*point.SPECIAL)})
    require(len(normal)==8 and {v for i in normal for v in families[i]}==set(cores)|set(point.SPECIAL),
            "Sale trigger vocabulary drift")
    return normal


def register(base):
    folder = base/prior.collect.ROOT
    old = read(folder/"frozen.json",prior.PIN)
    ledger = read(folder/"verified.json",TRAIN)
    require(ledger["plan"]==prior.PIN and old["training"]==stock.TRAIN and len(old["tasks"])==476
            and all(d[k] is v for d in (old,ledger) for k,v in FLAGS.items())
            and all(digest(Path(__file__).with_name(k))==v for d in (old["scripts"],ledger["sources"])
                    for k,v in d.items()),"Changed source data")
    actor = engine.build(verify=True)
    cores = replay.shield.families()
    tasks = []
    for q,row in zip(old["tasks"],ledger["rows"],strict=True):
        require(q["seed"]==row["seed"] and q["cohort"]==row["cohort"] and not row["fallback"],
                "Unmatched opening")
        inputs = point._inputs(base/"assessment142/train"/str(q["seed"]),q["step"])
        offer = point.select(q,inputs,cores)
        if offer:
            tasks.append(dict(q=q,offer=offer))
    require(len({t["q"]["seed"] for t in tasks})==len(tasks)>0,"Duplicate or absent decision")
    files = (Path(__file__),Path(point.__file__),Path(engine.__file__),engine.ADAPTER,
             Path(prior.__file__),Path(prior.collect.__file__))
    return dict(**FLAGS,ledger=TRAIN,source=prior.PIN,tasks=tasks,exclusions=excluded(),actor=digest(actor),
                features=list(point.FEATURES),scripts={p.name:digest(p) for p in files},openings=1200,
                selection="fund full deficit before upgrading, sell eligible singletons before pairs, merge",
                fallback="quarantine entire opening from fitting, retain outcomes for diagnostics"),actor


def spec(base,plan,actor,task):
    q = task["q"]
    seed = str(q["seed"])
    dst = base/ROOT/seed
    src = base/"assessment142/train"/seed
    launch = guard.pairs.spec_for(src,dst,dict(seed=q["seed"],plan=None),actor,plan["actor"])
    cfg = launch["settings"]
    require(cfg.pop("ARK_SCOUT")=="labels" and list(k for k in cfg if k.startswith("ARK_"))==["ARK_OFFLINE_BRANCH"]
            and launch["args"][2:5]==["policy","1",seed],"Unregistered intervention")
    del cfg["ARK_OFFLINE_BRANCH"]
    cfg["ARK_FUND"] = json.dumps(dict(**{k:q[k] for k in ("seed","round","step","slot","code","price")},
                                      gap=task["offer"]["gap"],cores=plan["exclusions"]))
    return launch


def events(folder,task):
    q = task["q"]
    rows = replay.shield.retain.raw(folder,b"ARK_FUND ")
    require([r["step"] for r in rows]==list(range(q["step"],q["step"]+2+task["offer"]["gap"]))
            and all(r["seed"]==q["seed"] and r["round"]==q["round"] for r in rows),"Incomplete funding")
    return rows


def collect(base,mode,jobs):
    root = base/ROOT
    plan,actor = register(base)
    if mode=="launch":
        root.mkdir(parents=True,exist_ok=False)
    pin = seal(root/"frozen.json",plan,mode=="launch")
    print(pin,len(plan["tasks"]),Counter(t["offer"]["gap"] for t in plan["tasks"]),flush=True)
    start = monotonic()
    def play(task):
        seed = task["q"]["seed"]
        dst = root/str(seed)
        launch = spec(base,plan,actor,task)
        if mode=="launch" or mode=="resume" and not dst.exists():
            guard.collect.run(dst,launch)
        MATCH(guard.read(dst/"plan.json"),launch,"Different engine")
        fallback = stock.check_launch(dst,None)
        return dict(seed=seed,fallback=fallback,steps=len(events(dst,task)))
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(play,plan["tasks"]):
            rows.append(row)
            if len(rows)%20==0:
                print(len(rows),round(monotonic()-start,1),flush=True)
    done = root/"complete.json"
    print(seal(done,dict(plan=pin,rows=rows),mode!="verify" and not done.exists()))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("mode",choices=("launch","resume","verify"))
    cli.add_argument("--jobs",type=int,choices=range(1,11),default=6)
    args = cli.parse_args()
    collect(args.base.resolve(),args.mode,args.jobs)
