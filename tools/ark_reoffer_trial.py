"""Freeze swap predictions on the previously used development set before replaying changed games."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_reoffer_collect as collect
import ark_reoffer_audit as audit
import ark_reoffer_experiment as experiment
import ark_level_replay as dev
from ark_fund_trial import CONTROL, FLAGS
from ark_reoffer_collect import guard, replay, stock, point, require, read, seal, digest, MATCH

ROOT = "assessment162/reoffer"
ARMS = ("original",*experiment.ARMS[3:])


def select(models,q,later=None):
    forecast = experiment.forecast(models,q["x"],later)
    return {k:forecast[k] for k in ARMS}


def prepare(base,pin):
    path = base/collect.ROOT
    trained = read(path/"model/model.json",pin)
    verified = read(path/"verified.json",trained["archive"])
    require(verified["plan"]==trained["plan"]==audit.PIN
            and all(digest(Path(__file__).with_name(k))==h for k,h in trained["scripts"].items())
            and all(v["held"] is None for v in trained["full"].values())
            and all(trained[k] is v for k,v in collect.FLAGS.items()),"Unknown or held-out fit")
    plan = read(path/"screened.json",audit.PIN)
    samples = experiment.samples(plan,verified)
    for stage,rows in samples.items():
        require(trained["full"][stage]["full"]["count"]==len(rows),"Different training set")
    actor = collect.engine.build(verify=True)
    src = base/dev.ROOT
    previous = read(src/"control/frozen.json",dev.PLAN)
    control = read(src/"verified.json",CONTROL)
    reference = control["rows"]
    training = read(base/collect.SOURCE/"verified.json",stock.TRAIN)["rows"]
    require(control["plan"]==dev.PLAN and all(control[k] is v for k,v in FLAGS.items())
            and len(reference)==len({r["seed"] for r in reference})==500 and
            not {r["seed"] for r in training}.intersection(r["seed"] for r in reference),"Contaminated set")
    engine,_ = dev.history.source(base/"assessment134",base/"assessment142","development")
    cores = replay.shield.families()
    tasks = []
    for group,r in zip(previous["groups"],reference,strict=True):
        home = src/"control"/str(group["seed"])
        MATCH(guard.read(home/"plan.json"),dev.history.invocation(engine,home,previous,group),"Mutated control")
        require(not r["fallback"] and all(r[k]==group[k] for k in ("seed","cohort"))
                and all(digest(home/f)==r[k] for f,k in (("engine.log","record"),("boards.jsonl","frames"),
                                                         ("games.json","settlement"))),"Control drift")
        choice = point.first(home,cores)
        if choice:
            q = dict(**group,**choice)
            tasks.append(dict(q=q,initial=select(trained["full"],q)))
    files = [Path(__file__),Path(audit.__file__),Path(collect.__file__)]
    return dict(**FLAGS,model=pin,control=CONTROL,primary="pc",actor=digest(actor),promotion=False,
                tasks=tasks,openings=500,scripts={f.name:digest(f) for f in files},
                criterion="more hidden wins with no main or entry losses, no fallback, human audit required",
                arms=list(ARMS)),actor,trained["full"],reference


def changed(t):
    return any(side!="original" for side in t["initial"].values())


def run(base,pin,mode,jobs):
    plan,actor,models,reference = prepare(base,pin)
    root = base/ROOT
    if mode=="launch":
        root.mkdir(parents=True,exist_ok=False)
    registration = seal(root/"frozen.json",plan,mode=="launch")
    rerun = [t for t in plan["tasks"] if changed(t)]
    print(registration,len(plan["tasks"]),len(rerun),flush=True)

    def one(t):
        q = t["q"]
        seed = q["seed"]
        home = base/dev.ROOT/"control"/str(seed)
        def visit(side,changes):
            dst = root/side/str(seed)
            spec = guard.pairs.spec_for(home,dst,dict(seed=seed,plan=None),actor,plan["actor"])
            cfg = spec["settings"]
            require(cfg.pop("ARK_SCOUT")=="observe" and cfg.pop("ARK_OFFLINE_BRANCH")==json.dumps({str(seed):None})
                    and not any(k.startswith("ARK_") for k in cfg) and spec["args"][2:5]==["policy","1",str(seed)],
                    "Unexpected override")
            cfg["ARK_SERIES"] = json.dumps(dict(seed=seed,changes=changes),sort_keys=True)
            if mode=="launch" or mode=="resume" and not dst.exists():
                guard.collect.run(dst,spec)
            MATCH(guard.read(dst/"plan.json"),spec,"Unexpected development action")
            return dst,stock.check_launch(dst,None),collect.receipt(dst,q,changes)
        try:
            row = audit.compare(home,q,visit)
            if row["veto"]:
                choices = dict.fromkeys(ARMS,"original")
            else:
                choices = select(models,q,row["later"])
                require(all((v=="original")== (t["initial"][k]=="original") for k,v in choices.items()),
                        "Second observation changed initial decision")
            return dict(**row,choices=choices)
        except Exception as e:
            raise ValueError(f"Invalid development replay {seed}") from e

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(one,rerun))
    for side in ("original","swap","end"):
        expected = [str(r["seed"]) for r in rows if side in r]
        current = sorted(p.name for p in (root/side).iterdir()) if (root/side).exists() else []
        MATCH(current,sorted(expected),"Extra or missing development replay")
    results = experiment.summarize(reference,rows,{r["seed"]:r["choices"] for r in rows},ARMS)
    fallback = [r["seed"] for r in rows if any(r["fallback"].values())]
    pc,origin = results["pc"],results["original"]
    passed = not fallback and pc["hcl"]>origin["hcl"] and all(pc[k]>=origin[k] for k in ("win","hid"))
    path = root/"verified.json"
    print(seal(path,dict(**FLAGS,plan=registration,rows=rows,results=results,fallback=fallback,
                         developmentGate=passed,promotion=False),mode!="verify" and not path.exists()))
    for arm in ARMS[:5]:
        print(arm,results[arm])


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("base",type=Path)
    cli.add_argument("model",help="Digest from ark_reoffer_experiment")
    cli.add_argument("mode",choices=("launch","resume","verify"))
    cli.add_argument("--jobs",type=int,choices=range(1,9),default=6)
    args = cli.parse_args()
    run(args.base.resolve(),args.model,args.mode,args.jobs)
