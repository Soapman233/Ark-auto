"""Re-evaluate the original player after every possible prefix of a funded merge."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_fund_experiment as first
import ark_prefix_build as engine
from ark_fund_audit import collect, guard, read, seal, digest, MATCH, stock, point, replay, require, FLAGS

ROOT = "assessment159/prefix"


def routes(gap,changes):
    """After a coincident greedy action, returning control gives the same continuation."""
    require(type(gap) is int and 1<=gap<=3 and all(type(i) is int and 1<=i<=gap+1 for i in changes)
            and changes==sorted(set(changes)),"Unordered interventions")
    result = [0]
    for i in range(1,gap+2):
        if i not in changes:
            result.append(result[-1])
        else:
            result.append(gap+1 if i==changes[-1] else i)
    return result


def register(base):
    parent = base/collect.ROOT
    src = read(parent/"frozen.json",first.audit.PIN)
    ledger = read(parent/"verified.json",first.VERIFIED)
    require(src["ledger"]==collect.TRAIN and ledger["plan"]==first.audit.PIN
            and all(d[k] is v for d in (src,ledger) for k,v in FLAGS.items())
            and ledger["runner"]==digest(Path(first.audit.__file__)) and all(
                digest(Path(__file__).with_name(k))==v for k,v in src["scripts"].items()),"Changed training archive")
    actor = engine.build(verify=True)
    tasks = []
    for task,row in zip(src["tasks"],ledger["rows"],strict=True):
        q = task["q"]
        require(row["seed"]==q["seed"] and row["cohort"]==q["cohort"] and not row["fallback"],"Bad reference")
        moves = [step-q["step"] for step,a,b in row["changes"] if step>q["step"]]
        tasks.append(dict(seed=q["seed"],routes=routes(task["offer"]["gap"],moves)))
    files = (Path(__file__),Path(engine.__file__),Path(first.audit.__file__),Path(first.__file__))
    plan = dict(**FLAGS,parent=first.VERIFIED,actor=digest(actor),tasks=tasks,
                scripts={p.name:digest(p) for p in files},
                selection="all sales prefixes, resume unchanged greedy policy after the last chosen sale",
                endpoints="0 is level, gap+1 is full funding, otherwise run exactly n sales")
    require(len(tasks)==len(set(r["seed"] for r in tasks))==391 and len(list(work(plan,src)))==220,
            "Training prefixes changed")
    return plan,src,actor


def work(plan,src):
    for row,t in zip(plan["tasks"],src["tasks"],strict=True):
        require(t["q"]["seed"]==row["seed"],"Crossed identities")
        for n in sorted(set(row["routes"])-{0,t["offer"]["gap"]+1}):
            yield t,n


def spec(base,src,actor,sha,t,n):
    q = t["q"]
    seed = str(q["seed"])
    require(type(n) is int and 1<=n<=t["offer"]["gap"],"Bad prefix length")
    home = base/"assessment142/train"/seed
    dst = base/ROOT/seed/str(n)
    req = guard.pairs.spec_for(home,dst,dict(seed=q["seed"],plan=None),actor,sha)
    settings = req["settings"]
    require(settings.pop("ARK_SCOUT")=="labels" and req["args"][2:5]==["policy","1",seed]
            and [k for k in settings if k.startswith("ARK_")]==["ARK_OFFLINE_BRANCH"],"Unexpected override")
    del settings["ARK_OFFLINE_BRANCH"]
    cfg = dict(**{k:q[k] for k in ("seed","round","step","slot","code","price")},
               gap=t["offer"]["gap"],cores=src["exclusions"],sales=n)
    settings["ARK_FUND"] = json.dumps(cfg)
    return dst,req


def run(base,mode,jobs):
    plan,src,actor = register(base)
    root = base/ROOT
    if mode=="launch":
        root.mkdir(parents=True,exist_ok=False)
    pin = seal(root/"frozen.json",plan,mode=="launch")
    tasks = list(work(plan,src))
    print(pin,len(tasks),Counter(n for _,n in tasks),flush=True)
    def one(pair):
        t,n = pair
        dst,cmd = spec(base,src,actor,plan["actor"],t,n)
        if mode=="launch" or mode=="resume" and not dst.exists():
            dst.parent.mkdir(exist_ok=True)
            guard.collect.run(dst,cmd)
        MATCH(guard.read(dst/"plan.json"),cmd,"Changed invocation")
        events = replay.shield.retain.raw(dst,b"ARK_FUND ")
        require(len(events)==n+1 and events[-1]["step"]==t["q"]["step"]+n,"Missing steps")
        return dict(seed=t["q"]["seed"],n=n,fallback=stock.check_launch(dst,None))
    done = root/"complete.json"
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for row in pool.map(one,tasks):
            rows.append(row)
            if len(rows)%25==0:
                print(len(rows),flush=True)
    print(seal(done,dict(plan=pin,rows=rows),mode!="verify" and not done.exists()))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("mode",choices=("launch","resume","verify"))
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=6)
    args=cli.parse_args()
    run(args.base.resolve(),args.mode,args.jobs)
