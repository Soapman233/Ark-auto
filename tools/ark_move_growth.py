"""Collect fresh, balanced opening blocks without sampling on losses or prior probes."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_move_collect as moves
import ark_scout_trial as previous
from ark_own_experiment import GROUPS, read, require
from ark_scout_collect import digest, expansion, play

RANGES = {"train":(142910000,1200),"development":(142920000,300)}


def schedule(cfg,split):
    # The old series register their own predecessors. Keep both the
    # published ranges and the previous independent series completely out.
    prior = previous.schedule(cfg)
    used = list(cfg["reserved"])+[[cfg["start"],cfg["blocks"]*cfg["size"]],
                                [previous.audit.ARCHIVE_FIRST,128]]
    for part in (previous.collect.previous,previous.collect.expansion,expansion.prior,previous.scout.prior.previous):
        used.append([part.FIRST,len(part.schedule(cfg))])
    used.extend([[expansion.FIRST,5*expansion.PER_TEAM],[previous.FIRST,len(prior)]])
    for part in (previous.collect,previous.scout.prior,previous.scout):
        used.extend([start,5*n] for start,n in part.SPLITS.values())
    require(len(GROUPS)==5 and list(GROUPS)==cfg["cohorts"][:5],"Changed teams")
    for start,n in RANGES.values():
        require(n%5==0 and n>0 and all(a+m<=start or start+n<=a for a,m in used),"Overlapping opening")
        used.append([start,n])
    start,n = RANGES[split]
    return [dict(seed=start+i,cohort=GROUPS[i%5],block=i%5) for i in range(n)]


def plan_for(archive,split,exe):
    original = moves.registration(archive,split,exe)
    cfg = read(archive.parent/"assessment121/cohort/config.json",previous.audit.COHORT_CONFIG)
    groups = schedule(cfg,split)
    for name,pin in moves.personal.SPLITS.items():
        used = {g["seed"] for g in read(archive/name/"frozen.json",pin)["groups"]}
        require(not used.intersection(g["seed"] for g in groups),"Overlap with original training or development")
    return dict(original,groups=groups,runner=digest(Path(__file__)),predecessor=original["runner"],
                ranges={k:list(v) for k,v in RANGES.items()},
                selection="all openings, no preview filter, four local moves after final formation",
                fallback="keep all in accounting, exclude from fitting, never silently resample")


def collect(archive,root,split,mode,jobs):
    exe = moves.build(verify=True)
    plan = plan_for(archive,split,exe)
    home = root/split
    if mode=="launch":
        home.mkdir(parents=True,exist_ok=False)
    expansion.seal(home/"frozen.json",plan,mode)
    start = monotonic()
    def one(group):
        return play(exe,home/str(group["seed"]),plan,group,mode)
    bad = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i,seed in enumerate(pool.map(one,plan["groups"]),1):
            if seed is not None:
                bad.append(seed)
            if i%20==0:
                print(split,i,round(monotonic()-start,1),"fallbacks",len(bad),flush=True)
    expansion.seal(home/"checked.json",dict(plan=digest(home/"frozen.json"),quarantined=bad),mode)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("archive",type=Path)
    cli.add_argument("root",type=Path)
    cli.add_argument("split",choices=RANGES)
    cli.add_argument("mode",choices=("launch","resume","verify"))
    cli.add_argument("--jobs",type=int,choices=range(1,11),default=6)
    args = cli.parse_args()
    collect(args.archive.resolve(),args.root.resolve(),args.split,args.mode,args.jobs)
