"""Freeze predictions on development openings before comparing either play order."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from time import monotonic

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_level_trial as trial
from ark_level_trial import FLAGS,ROOT,MATCH,history,digest,seal,require,read,point,experiment,audit
from ark_level_audit import guard,stock,collect,replay,SIDES

PLAN = "e085ec233ced1b8f0e59f79218253b0085a2ed7797220a4c1759355b9b73989c"


def prepare(base,save):
    plan,actors = trial.registration(base)
    root = base/ROOT
    MATCH(read(root/"control/frozen.json",PLAN),plan,"Unregistered development set")
    model = trial.policy_for(base)
    cores = replay.shield.families()
    tasks = []
    for group in plan["groups"]:
        folder = root/"control"/str(group["seed"])
        MATCH(guard.read(folder/"plan.json"),history.invocation(actors["control"],folder,plan,group),
              "Wrong control")
        q = point.first(folder,cores)
        if q:
            tasks.append(dict(group=group,point=q,forecast=experiment.forecast(model,q)))
    pin = seal(root/"forecasts.json",dict(**FLAGS,plan=PLAN,tasks=tasks,runner=digest(Path(__file__))),save)
    return root,plan,actors,tasks,pin


def spec(root,plan,actors,q,side):
    seed = str(q["seed"])
    result = guard.pairs.spec_for(root/"control"/seed,root/side/seed,collect.label(q),
                                  actors["branch"],plan["actors"]["branch"])
    cfg = result["settings"]
    require(side in SIDES and cfg.pop("ARK_SCOUT")=="observe"
            and [k for k in cfg if k.startswith("ARK_")]==["ARK_OFFLINE_BRANCH"],"Unexpected overrides")
    if side==q["base"]:
        cfg["ARK_OFFLINE_BRANCH"]="{}"
    return result


def run(base,mode,jobs):
    root,plan,actors,tasks,pin = prepare(base,mode=="launch")
    print("frozen",pin,len(tasks),flush=True)
    start = monotonic()
    def play(t):
        q = dict(**t["group"],**t["point"])
        fallback = []
        for side in SIDES:
            dst = root/side/str(q["seed"])
            launch = spec(root,plan,actors,q,side)
            if mode=="launch" or mode=="resume" and not dst.exists():
                guard.collect.run(dst,launch)
            MATCH(guard.read(dst/"plan.json"),launch,"Wrong arm")
            if stock.check_launch(dst,None if side==q["base"] else collect.label(q)):
                fallback.append(side)
        return dict(seed=q["seed"],fallback=fallback)
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(play,tasks):
            rows.append(row)
            if len(rows)%20==0:
                print(len(rows),round(monotonic()-start,1),flush=True)
    done = root/"complete.json"
    print(seal(done,dict(predictions=pin,rows=rows),mode!="verify" and not done.exists()))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("mode",choices=("launch","resume","verify"))
    cli.add_argument("--jobs",type=int,choices=range(1,11),default=6)
    args=cli.parse_args()
    run(args.base.resolve(),args.mode,args.jobs)
