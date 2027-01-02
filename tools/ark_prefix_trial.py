"""Freeze stepwise handoff forecasts on existing development openings, then collect missing prefixes."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_prefix_experiment as experiment
import ark_fund_review as funding
import ark_level_review as order
from ark_prefix_experiment import audit, guard, stock, policy, read, replay, MATCH, require, digest, seal
from ark_fund_trial import FLAGS

MODEL = "c933aa9e6e89b810744c88ab4e85c50a734406e91ed5871b71062126084343dd"
REFERENCE = "ac49fd377b6ecd272b790689ddacf89152d57872d5f3fa87a0aa7b011b2fb7b4"
ROOT = "assessment160"


def prepare(base,save):
    model = read(base/"assessment159/model/model.json",MODEL)
    require(model["full"]["held"] is None and model["archive"]==experiment.VERIFIED and
            all(digest(Path(__file__).with_name(k))==v for k,v in model["scripts"].items()),"Changed model")
    home = base/funding.ROOT
    prior = read(home/"frozen.json",funding.PLAN)
    orders = read(base/order.run.ROOT/"forecasts.json",order.PREDICTIONS)
    choices = {r["group"]["seed"]:r["forecast"]["choices"]["pc"] for r in orders["tasks"]}
    cores,gifts = replay.shield.families(),experiment.first.gifts()
    forecasts = {}
    for t in prior["tasks"]:
        q = t["q"]
        seed = q["seed"]
        obs = experiment.observations(home/str(seed),t,cores,gifts)
        forecasts[seed] = experiment.forecast(model["full"],obs,q["base"],choices[seed])
    # Do not use the end result, actual sale UID or later cards as a policy input.
    reference = read(home/"verified.json",REFERENCE)
    require(reference["plan"]==funding.PLAN and prior["control"]==funding.trial.CONTROL
            and all(d[k] is v for d in (prior,reference) for k,v in FLAGS.items()),"Unknown development set")
    train = read(base/audit.ROOT/"frozen.json",audit.PLAN)
    require(len(forecasts)==153 and not set(forecasts).intersection(r["seed"] for r in train["tasks"]),
            "Overlapping development data")
    actor = audit.batch.engine.build(verify=True)
    tasks = []
    for t,row in zip(prior["tasks"],reference["rows"],strict=True):
        q = t["q"]
        require(q["seed"]==row["seed"] and q["cohort"]==row["cohort"],"Changed development reference")
        changed = [step-q["step"] for step,a,b in row["changes"] if step>q["step"]]
        tasks.append(dict(seed=q["seed"],routes=audit.batch.routes(t["offer"]["gap"],changed),
                          forecast=forecasts[q["seed"]]))
    plan = dict(**FLAGS,primary="pc",model=MODEL,parent=REFERENCE,actor=digest(actor),tasks=tasks,
                promotion=False,runner=digest(Path(__file__)))
    require(len(list(audit.batch.work(plan,prior)))==80,"Wrong number of development prefixes")
    root = base/ROOT
    if save:
        root.mkdir(exist_ok=False)
    return plan,seal(root/"frozen.json",plan,save),prior,actor


def spec(base,source,actor,sha,t,n):
    q = t["q"]
    seed = str(q["seed"])
    dst = base/ROOT/seed/str(n)
    home = base/order.run.ROOT/"control"/seed
    launch = guard.pairs.spec_for(home,dst,dict(seed=q["seed"],plan=None),actor,sha)
    cfg = launch["settings"]
    require(1<=n<=t["offer"]["gap"] and cfg.pop("ARK_SCOUT")=="observe"
            and [k for k in cfg if k.startswith("ARK_")]==["ARK_OFFLINE_BRANCH"]
            and launch["args"][2:5]==["policy","1",seed],"Unexpected changes")
    del cfg["ARK_OFFLINE_BRANCH"]
    cfg["ARK_FUND"] = json.dumps(dict(**{k:q[k] for k in ("seed","round","step","slot","code","price")},
                                      gap=t["offer"]["gap"],cores=source["exclusions"],sales=n))
    return dst,launch


def run(base,mode,jobs):
    plan,pin,src,actor = prepare(base,mode=="launch")
    tasks = list(audit.batch.work(plan,src))
    print(pin,len(tasks),flush=True)
    def one(pair):
        t,n = pair
        dst,cmd = spec(base,src,actor,plan["actor"],t,n)
        if mode=="launch" or mode=="resume" and not dst.exists():
            dst.parent.mkdir(exist_ok=True)
            guard.collect.run(dst,cmd)
        MATCH(guard.read(dst/"plan.json"),cmd,"Different development invocation")
        events = replay.shield.retain.raw(dst,b"ARK_FUND ")
        require(len(events)==n+1 and events[-1]["step"]==t["q"]["step"]+n,"Missing steps")
        return dict(seed=t["q"]["seed"],n=n,fallback=stock.check_launch(dst,None))
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(one,tasks):
            rows.append(row)
            if len(rows)%20==0:
                print(len(rows),flush=True)
    done = base/ROOT/"complete.json"
    print(seal(done,dict(plan=pin,rows=rows),mode!="verify" and not done.exists()))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("mode",choices=("launch","resume","verify"))
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=5)
    args = cli.parse_args()
    run(args.base.resolve(),args.mode,args.jobs)
