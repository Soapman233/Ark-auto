"""Fresh four-seat training and development controls with no intervention."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_early_duel as previous
from ark_early_point import audit, branch, collect, digest, expansion, read, require

SPLITS = {"train": (133910000, 60), "development": (133920000, 40)}


def groups(cfg, split):
    names = list(branch.ref.COHORTS)
    require(len(names) == 5 and cfg["cohorts"][:5] == names, "Unexpected teams")
    old = cfg["reserved"] + [[cfg["start"], cfg["blocks"]*cfg["size"]], [audit.ARCHIVE_FIRST, 128],
        [collect.previous.FIRST, len(collect.previous.schedule(cfg))],
        [collect.expansion.FIRST, len(collect.expansion.schedule(cfg))],
        [expansion.prior.FIRST, len(expansion.prior.schedule(cfg))],
        [expansion.FIRST, 5*expansion.PER_TEAM], [previous.FIRST, len(previous.schedule(cfg))]]
    old.extend((start, 5*n) for start,n in collect.SPLITS.values())
    old.extend((start, 5*n) for name,(start,n) in SPLITS.items() if name != split)
    first, count = SPLITS[split]
    require(all(start+n <= first or first+count*5 <= start for start,n in old), "Overlapping range")
    return [dict(seed=first+i*5+j, block=j, cohort=name)
            for i in range(count) for j,name in enumerate(names)]


def freeze(source, split):
    cfg,_ = audit.split_plan(source/"config.json",audit.COHORT_FIRST,audit.COHORT_CONFIG)
    base = collect.freeze(source,"train")
    return dict(base, groups=groups(cfg, split), split=split, round=None, independent=False,
                selection="unmodified four-seat controls", runner=digest(Path(__file__)))


def run(source, root, split, mode, jobs):
    engine = collect.build(verify=True)
    plan = freeze(source,split)
    if mode == "launch":
        root.mkdir(parents=True,exist_ok=False)
    expansion.seal(root/"frozen.json",plan,mode)
    def one(g):
        home = root/str(g["seed"])
        spec = collect.invocation(engine,home,plan,g)
        if mode == "launch" or (mode == "resume" and not home.exists()):
            collect.run(home,spec)
        audit.match(read(home/"plan.json"),spec,"Wrong baseline")
        if collect.previous.layout_fallbacks(home):
            return g["seed"]
        audit.check_log(home,1)
        return None
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        bad = []
        for i,seed in enumerate(pool.map(one,plan["groups"]),1):
            if seed is not None:
                bad.append(seed)
            if i%20 == 0:
                print(split, i, "quarantined", len(bad), flush=True)
    expansion.seal(root/"checked.json",dict(plan=digest(root/"frozen.json"),quarantined=bad),mode)
    return plan,bad


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("root",type=Path)
    cli.add_argument("split",choices=SPLITS)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--launch",action="store_true")
    group.add_argument("--resume",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    args = cli.parse_args()
    run(args.source.resolve(),args.root.resolve(),args.split,
        "launch" if args.launch else "resume" if args.resume else "verify",args.jobs)
