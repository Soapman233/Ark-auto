"""Repeat unchanged 134 opening lists with no teammate-based search filter."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from time import monotonic

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_personal as personal
import ark_scout_collect as collector
from ark_move_build import build
from ark_own_experiment import read, require, samples
from ark_scout_collect import digest


def registration(archive, split, engine):
    pin = personal.SPLITS[split]
    old = read(archive/split/"frozen.json",pin)
    personal.environment(old)
    dataset,_ = samples(archive,split=="train")
    require([dict(seed=r["seed"],block=r["block"],cohort=r["cohort"]) for r in dataset]==old["groups"]
            and old["split"]==split and not old["independent"]
            and old["seat"]==0 and old["round"]==15 and old["teacher"]=="unmasked-0.4.0"
            and old["intervention"]==("labels" if split=="train" else "observe"),"Changed sample frame")
    return dict(old,parent=pin,engine=digest(engine),runner=digest(Path(__file__)),trials=0,
                selection="post-layout four distinct operators to empty tiles without team preview")


def collect(archive,root,split,mode,jobs):
    exe = build(verify=True)
    plan = registration(archive,split,exe)
    home = root/split
    if mode=="launch":
        home.mkdir(parents=True,exist_ok=False)
    collector.expansion.seal(home/"frozen.json",plan,mode)
    start = monotonic()
    def one(group):
        return collector.play(exe,home/str(group["seed"]),plan,group,mode)
    groups = plan["groups"]
    # Fail on the very first input before submitting the rest of the batch.
    require(one(groups[0]) is None,"First opening had layout fallback")
    print(split,1,round(monotonic()-start,1),flush=True)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        bad = []
        for i,seed in enumerate(pool.map(one,groups[1:]),2):
            if seed is not None:
                bad.append(seed)
            if i%20==0:
                print(split,i,round(monotonic()-start,1),"fallbacks",len(bad),flush=True)
    collector.expansion.seal(home/"checked.json",dict(plan=digest(home/"frozen.json"),quarantined=bad),mode)
    require(not bad,"Unexpected layout fallback")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("archive",type=Path)
    cli.add_argument("root",type=Path)
    cli.add_argument("split",choices=personal.SPLITS)
    cli.add_argument("mode",choices=("launch","resume","verify"))
    cli.add_argument("--jobs",type=int,choices=range(1,11),default=6)
    args = cli.parse_args()
    collect(args.archive.resolve(),args.root.resolve(),args.split,args.mode,args.jobs)
