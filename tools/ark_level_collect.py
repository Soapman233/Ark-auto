"""Compare upgrading first to merging first, with the other three seats unchanged."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from time import monotonic

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_level_point as point
import ark_merge_collect as prior
from ark_merge_collect import FLAGS, MATCH, engine, stock, guard, digest, read, require, seal, mark

PRIOR = {"assessment153/merge":"bed00d8c32f52cdaac02583fbd8326b1a2b528446d225323d48963c358b1f93d",
         "assessment152/sales":"86bcc1a649b5f1e70096c0ac29695d35a84393cb01165be96a433f54643c56e7"}
ROOT = "assessment155/level"
SIDES = ("level","merge")


def register(base):
    h = base/"assessment142"
    control,template = stock.audit.source(base/"assessment134",h,"train")
    train = read(h/"train/verified.json",stock.TRAIN)
    require(train["split"]=="train" and not train["quarantined"] and template["teacher"]=="unmasked-0.4.0"
            and len(train["rows"])==1200 and train["plan"]==stock.audit.PINS["train"],"Not training")
    actor = engine.build(verify=True)
    archives = {name:{r["seed"] for r in read(base/name/"verified.json",pin)["rows"]}
                for name,pin in PRIOR.items()}
    cores = {i for f in stock.families() for i in f}
    tasks = []
    for g,row in zip(template["groups"],train["rows"],strict=True):
        home = h/"train"/str(g["seed"])
        require(not row["fallback"] and all(row[k]==v for k,v in g.items()),"Group drift")
        MATCH(guard.read(home/"plan.json"),stock.audit.invocation(control,home,template,g),"Wrong training source")
        q = point.first(home,cores)
        if q:
            reused = next((k for k,ids in archives.items() if g["seed"] in ids),None)
            tasks.append(dict(**g,**q,reuse=reused))
    require(len({q["seed"] for q in tasks})==476 and Counter(q["base"] for q in tasks)=={"level":124,"merge":352},
            "Different selection")
    files = [Path(__file__),Path(point.__file__),Path(engine.__file__),Path(stock.__file__),
             Path(guard.pairs.__file__),Path(guard.collect.__file__),Path(prior.__file__)]
    return dict(**FLAGS, openings=1200, tasks=tasks, actor=digest(actor), original=template["engine"],
                training=stock.TRAIN, reuse=PRIOR, features=list(point.FEATURES),
                scripts={p.name:digest(p) for p in files}, arms=list(SIDES),
                selection="first level 4 vs merge conflict, cannot pay both from current funds",
                fallback="quarantine both for fitting, retain for reporting", absent="keep original"),actor


def label(q):
    first = q["base"]=="level"
    upgrade = dict(kind="level")
    merge = dict(kind="buy",idx=q["slot"])
    return dict(seed=q["seed"],plan=mark(q),actions=[4,1] if first else [1,4],
                original=upgrade if first else merge,changed=merge if first else upgrade)


def path(base,q,side):
    if side==q["base"] and q["reuse"]:
        require(q["reuse"] in PRIOR,"Unknown archive")
        return base/q["reuse"]/"original"/str(q["seed"])
    return base/ROOT/side/str(q["seed"])


def invocation(home,dst,q,side,actor,pin):
    require(side in SIDES,"Unknown strategy")
    launch = guard.pairs.spec_for(home,dst,label(q),actor,pin)
    cfg = launch["settings"]
    require(cfg.pop("ARK_SCOUT")=="labels" and [k for k in cfg if k.startswith("ARK_")]==["ARK_OFFLINE_BRANCH"]
            and launch["args"][2:5]==["policy","1",str(q["seed"])],"Unexpected overrides")
    if side==q["base"]:
        cfg["ARK_OFFLINE_BRANCH"]="{}"
    return launch


def run(base,mode,jobs):
    plan,actor = register(base)
    root = base/ROOT
    if mode=="launch":
        root.mkdir(parents=True,exist_ok=False)
    frozen = seal(root/"frozen.json",plan,mode=="launch")
    print(frozen,len(plan["tasks"]),Counter(q["reuse"] for q in plan["tasks"]),flush=True)
    start = monotonic()
    def play(q):
        home = base/"assessment142/train"/str(q["seed"])
        fallback = []
        for side in SIDES:
            dst = path(base,q,side)
            spec = invocation(home,dst,q,side,actor,plan["actor"])
            if dst.parent.parent==root and (mode=="launch" or mode=="resume" and not dst.exists()):
                guard.collect.run(dst,spec)
            MATCH(guard.read(dst/"plan.json"),spec,"Unexpected simulator or override")
            if stock.check_launch(dst,None if side==q["base"] else label(q)):
                fallback.append(side)
        return dict(seed=q["seed"],fallback=fallback)
    summary = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(play,plan["tasks"]):
            summary.append(row)
            if len(summary)%20==0:
                print(len(summary),round(monotonic()-start,1),flush=True)
    done = root/"complete.json"
    print(seal(done,dict(plan=frozen,rows=summary),mode!="verify" and not done.exists()))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("mode",choices=("launch","resume","verify"))
    cli.add_argument("--jobs",type=int,choices=range(1,11),default=6)
    args = cli.parse_args()
    run(args.base.resolve(),args.mode,args.jobs)
