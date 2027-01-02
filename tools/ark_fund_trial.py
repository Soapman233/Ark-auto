"""Apply the frozen funding rule to an existing development split. No new fit or independent claim."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_fund_experiment as experiment
import ark_level_review as old
from ark_fund_experiment import policy, collect, point, replay, require, read, seal, digest
from ark_level_replay import FLAGS, MATCH, guard, stock

MODEL = "16a9873c414726a88c8849756f9c042899dfe216667afc959f8b8fb800ee6d7f"
CONTROL = "ff7b61ce5a4ac8aae3da08778ae490aeb718e96ab00c09c5e52bd311a5c77aea"
ROOT = "assessment158"


def prepare(base,save):
    model = read(base/"assessment157/model/model.json",MODEL)
    require(model["archive"]==experiment.VERIFIED and model["full"]["held"] is None and
            all(digest(Path(__file__).with_name(k))==v for k,v in model["scripts"].items()),"Model drift")
    train = read(base/collect.ROOT/"verified.json",experiment.VERIFIED)
    src = base/old.run.ROOT
    prior_plan = read(src/"control/frozen.json",old.run.PLAN)
    previous = read(src/"forecasts.json",old.PREDICTIONS)
    dev = prior_plan["groups"]
    require(len(dev)==len({g["seed"] for g in dev})==500 and len(previous["tasks"])==189 and
            not {g["seed"] for g in dev}.intersection(r["seed"] for r in train["rows"]),"Overlapping samples")
    actor = collect.engine.build(verify=True)
    cores,gear = replay.shield.families(),experiment.gifts()
    tasks = []
    for t in previous["tasks"]:
        q = dict(**t["group"],**t["point"])
        folder = src/"control"/str(q["seed"])
        require(t["group"] in dev and point.level.first(folder,cores)==t["point"],"Changed development input")
        data = point._inputs(folder,q["step"])
        offer = point.select(q,data,cores)
        if offer:
            task = dict(q=q,offer=offer)
            x = policy.features(task,data,cores,gear)
            tasks.append(dict(task,forecast=experiment.forecast(model["full"],x),x=x))
    require(tasks and len({t["q"]["seed"] for t in tasks})==len(tasks),"Incomplete development registration")
    plan = dict(**FLAGS,previous=old.PREDICTIONS,control=CONTROL,model=MODEL,runner=digest(Path(__file__)),
                actor=digest(actor),exclusions=collect.excluded(),tasks=tasks,primary="pc",promotion=False,
                reason="Existing development openings. Freeze before generating funding outcomes.")
    root = base/ROOT
    if save:
        root.mkdir(exist_ok=False)
    pin = seal(root/"frozen.json",plan,save)
    return plan,pin,actor


def spec(base,plan,actor,task):
    q = task["q"]
    seed = str(q["seed"])
    src = base/old.run.ROOT/"control"/seed
    dst = base/ROOT/seed
    launch = guard.pairs.spec_for(src,dst,dict(seed=q["seed"],plan=None),actor,plan["actor"])
    cfg = launch["settings"]
    require(cfg.pop("ARK_SCOUT")=="observe" and [k for k in cfg if k.startswith("ARK_")]==["ARK_OFFLINE_BRANCH"]
            and launch["args"][2:5]==["policy","1",seed],"Unregistered override")
    del cfg["ARK_OFFLINE_BRANCH"]
    cfg["ARK_FUND"] = json.dumps(dict(**{k:q[k] for k in ("seed","round","step","slot","code","price")},
                                      gap=task["offer"]["gap"],cores=plan["exclusions"]))
    return launch


def run(base,mode,jobs):
    plan,pin,actor = prepare(base,mode=="launch")
    root = base/ROOT
    print("frozen",pin,len(plan["tasks"]),Counter(t["offer"]["gap"] for t in plan["tasks"]),flush=True)
    def play(t):
        seed = t["q"]["seed"]
        dst = root/str(seed)
        cmd = spec(base,plan,actor,t)
        if mode=="launch" or mode=="resume" and not dst.exists():
            guard.collect.run(dst,cmd)
        MATCH(guard.read(dst/"plan.json"),cmd,"Engine drift")
        return dict(seed=seed,fallback=stock.check_launch(dst,None),steps=len(collect.events(dst,t)))
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(play,plan["tasks"]):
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
    args = cli.parse_args()
    run(args.base.resolve(),args.mode,args.jobs)
