"""Collect same-opening R15 layout labels for training only. Never launches a device."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_branch as branch
from alpha040_lineups import ENGINE, digest, read, require
import ark_followup_validate as previous
from ark_hidden_build import build
import ark_pair_audit as audit
import ark_trade_expand as expansion

# No prior failed games are selected for the model. Replay those separately as fixtures.
SPLITS = {"train":(126940000,80), "development":(126950000,40)}


def schedule(cfg, split):
    first, size = SPLITS[split]
    cohorts = list(branch.ref.COHORTS)
    require(cfg["cohorts"][:5] == cohorts and len(cohorts)==5, "Unexpected roster order")
    reserved = cfg["reserved"]+[[cfg["start"],cfg["blocks"]*cfg["size"]],[audit.ARCHIVE_FIRST,128],
                               [previous.FIRST,len(previous.schedule(cfg))],
                               [expansion.FIRST,len(expansion.schedule(cfg))]]
    reserved += [[start,n*5] for key,(start,n) in SPLITS.items() if key!=split]
    require(all(start+n<=first or start>=first+size*5 for start,n in reserved), "Overlapping splits")
    return [dict(seed=first+j*5+i, block=i, cohort=name) for j in range(size) for i,name in enumerate(cohorts)]


def freeze(source, split):
    cfg, _ = audit.split_plan(source/"config.json",audit.COHORT_FIRST,audit.COHORT_CONFIG)
    engine = build(verify=True)
    ref = branch.ref
    for name in ref.EXPECTED:
        ref.read_verified((ref.SOURCE if name.endswith(".py") else ref.WEIGHTS.parent)/name)
    groups = schedule(cfg,split)
    banks = {}
    for group in groups[:5]:
        template = dict(group,seed=audit.COHORT_FIRST+16*group["block"])
        env = previous.trial.settings(source,template)
        del env["ECON_COOP_NETS"]
        require(not any(k.startswith("ARK_") for k in env),"Unexpected intervention")
        banks[group["cohort"]] = env
    return dict(offline=True, verifiedLive=False, deviceInputs=0, deployed=False,
                split=split, groups=groups, banks=banks, networks=ref.EXPECTED,
                original=digest(ENGINE), engine=digest(engine), collector=digest(Path(__file__)),
                teacher="unmasked-0.4.0", seat=0, round=15, primary="hcl", unit="opening")


def invocation(engine, folder, plan, group):
    settings = dict(plan["banks"][group["cohort"]], SH_PREP_DUMP=str(folder/"boards.jsonl"))
    return dict(args=[str(engine),str(folder),"policy","1",str(group["seed"]),str(branch.ref.WEIGHTS),"1","1"],
                settings=settings,models=plan["networks"],engine=plan["engine"])


def clean_env():
    return {k:v for k,v in os.environ.items() if not k.upper().startswith(
            ("SH_","ECON_","SP_","UPEVAL_","ARK_"))}


def run(folder,spec):
    folder.mkdir(parents=True,exist_ok=False)
    branch.save(folder/"plan.json",spec)
    options = {"creationflags":subprocess.BELOW_NORMAL_PRIORITY_CLASS} if os.name=="nt" else {}
    with (folder/"engine.log").open("xb") as log:
        subprocess.run(spec["args"],cwd=ENGINE.parents[3],env={**clean_env(),**spec["settings"]},
                       stdout=log,stderr=subprocess.STDOUT,check=True,timeout=240,**options)


def collect(source, root, split, jobs):
    engine = build(verify=True)
    plan = freeze(source,split)
    root.mkdir(parents=True,exist_ok=False)
    branch.save(root/"frozen.json",plan)
    print("Frozen",digest(root/"frozen.json"),flush=True)
    def one(group):
        folder=root/str(group["seed"])
        run(folder,invocation(engine,folder,plan,group))
        return previous.layout_fallbacks(folder)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        fallback = []
        for i,result in enumerate(pool.map(one,plan["groups"]),1):
            if result:
                fallback.append(plan["groups"][i-1]["seed"])
            if i%20==0:
                print("Played",i,flush=True)
    print("Quarantined",fallback)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("root",type=Path)
    cli.add_argument("split",choices=SPLITS)
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    opts=cli.parse_args()
    collect(opts.source.resolve(),opts.root.resolve(),opts.split,opts.jobs)
