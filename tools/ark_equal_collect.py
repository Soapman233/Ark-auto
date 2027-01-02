"""Freeze all R10 equal-price opportunities on the 142 training block. No live execution."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
from pathlib import Path
import sys
from time import monotonic

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_guard_run as guard
import ark_equal_offer as offer
import ark_growth_audit as audit
from ark_own_experiment import require, read, seal
from ark_scout_collect import digest

TRAIN = "dbb2a4381b293524eba6d7c1e7abeb39120f2a1f471e3c5d126538bc2b2567c5"
SIDES = ("original","changed")
FLAGS = dict(trainingOnly=True,independent=False,offline=True,deviceInputs=0,deployed=False,verifiedLive=False)


def registration(batch):
    src = batch/"train"
    exe,plan = audit.source(batch.parent/"assessment134",batch,"train")
    rows = read(src/"verified.json",TRAIN)
    require(rows["split"]=="train" and rows["plan"]==audit.PINS["train"] and
            rows["quarantined"]==[] and len(plan["groups"])==1200,"Wrong training block")
    tasks = []
    for g,row in zip(plan["groups"],rows["rows"],strict=True):
        home = src/str(g["seed"])
        require(all(row[k]==v for k,v in g.items()) and not row["fallback"],"Mismatched training seed")
        guard.audit.match(guard.read(home/"plan.json"),audit.invocation(exe,home,plan,g),"Wrong launch")
        q = offer.first(home)
        if q is not None:
            tasks.append(dict(**g,**q))
    actor = guard.engine.build(verify=True)
    pin = dict(**FLAGS,source=TRAIN,control=plan["engine"],actor=digest(actor),openings=len(rows["rows"]),
               scripts={f.name:digest(f) for f in (Path(__file__),Path(offer.__file__),
                        Path(guard.__file__),Path(guard.pairs.__file__),Path(audit.__file__))},
               arms=list(SIDES),tasks=tasks,round=10,turn="first purchase with a different same-price operator",
               priorSale=False,originalCourt=False,merge=False,deploy=False,unit="four-seat opening",
               absent="retain original",fallback="quarantine both, report count, do not replace")
    return pin,actor


def label(q):
    old,new = q["original"],q["changed"]
    require(q["round"]==10 and old["price"]==new["price"]==q["price"]>0 and q["gold"]>=q["price"]
            and 1<=q["room"]<=10 and old["core"] is False and old["baseId"]!=new["baseId"]
            and old["slot"]!=new["slot"] and old["index"]==q["expected"]!=q["alternative"]==new["index"]
            and all(0<=c["index"]<q["count"] and 0<=c["slot"]<8 for c in (old,new)),"Mismatched offers")
    mark = {k:q[k] for k in ("step","round","count","expected","alternative")}
    return dict(seed=q["seed"],plan=mark,actions=[1,1],original=dict(kind="buy",idx=old["slot"]),
                changed=dict(kind="buy",idx=new["slot"]))


@lru_cache(maxsize=1)
def families():
    return guard.point.families()


def spec(home,folder,q,side,actor,sha):
    require(side in SIDES,"Unknown arm")
    tag = label(q)
    launch = guard.pairs.spec_for(home,folder,tag,actor,sha)
    cfg = launch["settings"]
    require(cfg.pop("ARK_SCOUT")=="labels" and launch["args"][2:5]==["policy","1",str(q["seed"])]
            and [k for k in cfg if k.startswith("ARK_")]==["ARK_OFFLINE_BRANCH"],"Unexpected override")
    if side=="original":
        cfg["ARK_OFFLINE_BRANCH"]="{}"
    card = q[side]
    cfg["ARK_GUARD_FIELD"]=json.dumps(dict(seed=q["seed"],step=q["step"],round=10,code=card["code"],
                    slot=card["slot"],tier=card["tier"],families=families(),deploy=False))
    return launch


def check_launch(folder,change):
    """The historical fallback helper is control-only. Check the specified arm even on a fallback."""
    lines = (folder/"engine.log").read_bytes().splitlines()
    status = json.loads(lines[-1])
    gen = status["gen"]
    n = gen["fallback"]
    require(type(n) is int and n>=0 and 0<gen["applied"]<=gen["changed"]<=gen["picks"]
            and gen["applied"]+n<=gen["picks"],"Wrong layout count")
    if not n:
        guard.audit.check_log(folder,1,change)
        return 0
    sizes = guard.read(folder/"tok.json")
    require(status["out"]==str(folder) and status["mode"]=="policy" and status["games"]==4
            and not status["errors"] and (status["N"],status["K"])==(sizes["N"],sizes["K"])
            and not gen["errors"] and gen["applied"]>0,"Invalid fallback")
    events = [json.loads(line[11:]) for line in lines if line.startswith(b"ARK_BRANCH ")]
    require(len(events)==int(change is not None),"Unexpected branch count")
    if change:
        event, = events
        for field,arm in (("original","original"),("appliedChoice","changed")):
            guard.audit.match(json.loads(event.pop(field)),change[arm],"Incorrect replacement")
        guard.audit.match(event,dict(change["plan"],seed=change["seed"],band="band_bonus"),"Bad prefix")
    return n


def run(batch,out,mode,jobs):
    frozen,actor = registration(batch)
    if mode=="launch":
        out.mkdir(parents=True,exist_ok=False)
    pin = seal(out/"frozen.json",frozen,mode=="launch")
    tasks = [(q,side) for q in frozen["tasks"] for side in SIDES]
    print(pin,len(tasks),"replays",flush=True)
    start = monotonic()
    def one(entry):
        q,side = entry
        name = str(q["seed"])
        home = batch/"train"/name
        folder = out/side/name
        plan = spec(home,folder,q,side,actor,frozen["actor"])
        if mode=="launch" or (mode=="resume" and not folder.exists()):
            guard.collect.run(folder,plan)
        guard.audit.match(guard.read(folder/"plan.json"),plan,"Wrong arm")
        if check_launch(folder,None if side=="original" else label(q)):
            return q["seed"],side
        return None
    bad = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i,answer in enumerate(pool.map(one,tasks),1):
            if answer:
                bad.append(list(answer))
            if i%40==0 or i==len(tasks):
                print(i,round(monotonic()-start,2),"seconds, fallbacks",bad,flush=True)
    done = out/"complete.json"
    seal(done,dict(plan=pin,executions=len(tasks),quarantined=bad),mode!="verify" and not done.exists())


if __name__=="__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("batch",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("mode",choices=("launch","resume","verify"))
    parser.add_argument("--jobs",type=int,choices=range(1,13),default=6)
    args = parser.parse_args()
    run(args.batch.resolve(),args.out.resolve(),args.mode,args.jobs)
