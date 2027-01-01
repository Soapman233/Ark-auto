"""Generate fresh unselected four-seat training controls, including games without a sale."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_branch as branch
from alpha040_lineups import digest, require, read
import ark_hold_trial as hold
import ark_followup_validate as previous
import ark_pair_audit as audit

FIRST, SIZE = 125930000, 50


def schedule(cfg):
    cohorts = list(previous.value.COHORTS)
    require(cfg["cohorts"][:5]==cohorts and len(cohorts)==5, "Wrong roster order")
    groups = [dict(seed=FIRST+i*SIZE+j,block=i,cohort=c) for i,c in enumerate(cohorts) for j in range(SIZE)]
    reserved = cfg["reserved"]+[[cfg["start"],cfg["blocks"]*cfg["size"]],[audit.ARCHIVE_FIRST,128],
                               [previous.FIRST,len(previous.schedule(cfg))]]
    require(all(s+n<=FIRST or s>=FIRST+len(groups) for s,n in reserved), "Collection overlap")
    return groups


def freeze(source,selection,engine):
    base = hold.freeze(source,selection,engine)
    return dict(base,groups=schedule(read(source/"config.json")),arms=["observe"],
                expansion=digest(Path(__file__)),schedule=digest(Path(previous.__file__)))


def collect(source,selection,root,jobs):
    engine = hold.build(verify=True)
    plan = freeze(source,selection,engine)
    root.mkdir(parents=True,exist_ok=False)
    branch.save(root/"frozen.json",plan)
    print("Frozen",digest(root/"frozen.json"),flush=True)
    clean = {k:v for k,v in os.environ.items() if not k.upper().startswith(
        ("SH_", "ECON_", "SP_", "UPEVAL_", "ARK_"))}
    def one(group):
        folder = root/str(group["seed"])/"observe"
        spec = previous.settings(engine,source,folder,plan,group,"observe")
        folder.mkdir(parents=True,exist_ok=False)
        branch.save(folder/"plan.json",spec)
        with (folder/"engine.log").open("xb") as stream:
            subprocess.run(spec["args"],cwd=hold.ENGINE.parents[3],env={**clean,**spec["settings"]},
                           stdout=stream,stderr=subprocess.STDOUT,check=True,timeout=180)
        return previous.layout_fallbacks(folder)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        fallback = []
        for n,result in enumerate(pool.map(one,plan["groups"]),1):
            if result:
                fallback.append(plan["groups"][n-1]["seed"])
            if n%10==0:
                print("Controls",n,flush=True)
    print("Layout fallback",fallback)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for k in ("source","selection","root"):
        cli.add_argument(k,type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    o = cli.parse_args()
    collect(o.source.resolve(),o.selection.resolve(),o.root.resolve(),o.jobs)
