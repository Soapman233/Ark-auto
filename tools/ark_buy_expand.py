"""Additional training-only four-seat R12 controls and single-choice interventions."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_buy_pairs as pairs
from ark_buy_pairs import points,audit,branch,collect,digest,read,require
import ark_swap_trial as prior

FIRST, PER_TEAM = 130970000, 100


def freeze(source):
    cfg,_ = audit.split_plan(source/"config.json",audit.COHORT_FIRST,audit.COHORT_CONFIG)
    base = collect.freeze(source,"train")
    teams = list(branch.ref.COHORTS)
    used = cfg["reserved"]+[[cfg["start"],cfg["blocks"]*cfg["size"]],[audit.ARCHIVE_FIRST,128],
            [collect.previous.FIRST,len(collect.previous.schedule(cfg))],
            [collect.expansion.FIRST,len(collect.expansion.schedule(cfg))],
            [prior.FIRST,len(prior.schedule(cfg))]]
    used.extend([first,size*5] for first,size in collect.SPLITS.values())
    require(len(teams)==5 and all(start+n<=FIRST or FIRST+5*PER_TEAM<=start for start,n in used),
            "Overlapping openings")
    groups = [dict(seed=FIRST+5*j+i,block=i,cohort=name)
              for j in range(PER_TEAM) for i,name in enumerate(teams)]
    return dict(base,groups=groups,split="extra-train",round=12,arms=list(pairs.ARMS),
                selection="first eligible greedy refresh",runner=digest(Path(__file__)),
                controlCode=digest(Path(pairs.__file__)),selector=digest(Path(points.__file__)))


def control(src,plan,group,engine,mode,book):
    folder = src/str(group["seed"])
    spec = collect.invocation(engine,folder,plan,group)
    if mode=="launch" or (mode=="resume" and not folder.exists()):
        collect.run(folder,spec)
    audit.match(read(folder/"plan.json"),spec,"Wrong baseline")
    audit.check_log(folder,1)
    x = points.point(folder,book)
    return dict(**group,**x) if x is not None else None


def seal(path,value,mode):
    if mode=="launch" or (mode=="resume" and not path.exists()):
        branch.save(path,value)
    audit.match(read(path),value,"Different "+path.name)
    print(path.name,digest(path),flush=True)


def run(source,out,mode,jobs):
    src = out/"refresh"
    if mode=="launch":
        out.mkdir(parents=True,exist_ok=False)
    plan = freeze(source)
    seal(out/"frozen.json",plan,mode)
    book = points.catalog()
    engine = points.build(verify=True)
    tasks = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        def first(group):
            return control(src,plan,group,engine,mode,book)
        for i,r in enumerate(pool.map(first,plan["groups"]),1):
            if r is not None:
                tasks.append(r)
            if i%50==0:
                print("Base",i,"eligible",len(tasks),flush=True)
        exe,sha = audit.offline_engine()
        locked = dict(plan=digest(out/"frozen.json"),tasks=tasks,key=points.key(tasks),engine=sha)
        seal(out/"decisions.json",locked,mode)
        def replay(q):
            return pairs.trial(src,out,*q,exe,sha,mode)
        results = {}
        for i,(seed,arm,base,changed) in enumerate(pool.map(replay,[(r,a) for r in tasks
                                                                  for a in pairs.ARMS[1:]]),1):
            record = results.setdefault(seed,dict(seed=seed,refresh=base))
            require(record["refresh"]==base and arm not in record,"Repeated or inconsistent result")
            record[arm] = changed
            if i%50==0:
                print("Branches",i,flush=True)
    require(list(results)==[q["seed"] for q in tasks],"Missing training seed")
    rows = list(results.values())
    report = dict(plan=digest(out/"decisions.json"),results=rows,summary={a:pairs.gains(rows,a) for a in pairs.ARMS})
    seal(out/"report.json",report,mode)
    print(report["summary"])
    return tasks,rows


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("source","out"):
        cli.add_argument(name,type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--launch",action="store_true")
    group.add_argument("--resume",action="store_true",help="Run only missing directories")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    args = cli.parse_args()
    run(args.source.resolve(),args.out.resolve(),
        "launch" if args.launch else "resume" if args.resume else "verify",args.jobs)
