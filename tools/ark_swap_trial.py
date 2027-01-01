"""Preregister a fresh paired test of the frozen R13 policy against full AlphaArk 0.4.0."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_swap_fit as fit
from ark_swap_fit import audit, branch, context, digest, read, require
from ark_hidden_collect import ENGINE, previous, expansion
import ark_hidden_collect as collect

FIRST, PER_TEAM = 127960000, 96


def schedule(cfg):
    cohorts=list(branch.ref.COHORTS)
    require(len(cohorts)==5 and cfg["cohorts"][:5]==cohorts,"Wrong roster")
    count=len(cohorts)*PER_TEAM
    used=cfg["reserved"]+[[cfg["start"],cfg["blocks"]*cfg["size"]],[audit.ARCHIVE_FIRST,128],
                          [previous.FIRST,len(previous.schedule(cfg))],[expansion.FIRST,len(expansion.schedule(cfg))]]
    used.extend([first,n*len(cohorts)] for first,n in collect.SPLITS.values())
    require(all(start+n<=FIRST or FIRST+count<=start for start,n in used),"Reserved openings")
    return [dict(seed=FIRST+j*len(cohorts)+i,block=i,cohort=name) for j in range(PER_TEAM)
            for i,name in enumerate(cohorts)]


def freeze(source,prior,root):
    base=collect.freeze(source,"train")
    audit.match(read(prior/"train/frozen.json"),base,"Different training data")
    model=read(root/"context-model.json")
    audit.match(model["provenance"],fit.provenance(prior,root),"Changed policy inputs")
    require(model["rule"]==context.RULE and model["version"]==context.VERSION and
            model["deployed"] is False and model["offline"] is True,"Wrong model")
    require(all("ECON_COOP_NETS" not in v and not any(k.startswith("ARK_") for k in v)
                for v in base["banks"].values()),"Model substitution")
    _,challenger=audit.offline_engine()
    return dict(groups=schedule(read(source/"config.json")),banks=base["banks"],networks=base["networks"],
                model=digest(root/"context-model.json"),script=digest(Path(__file__)),
                engine=digest(ENGINE),challenger=challenger,primary="hcl",unit="opening",
                report=["win","hid","hcl","R14 distinct deployed court cores"],
                interval="Bonferroni 97.5% exact marginal binomial limits for paired gains and losses",
                decision="first R13 swap",requireGains=True,requirePositiveLower95=True,
                requireNoMainRegression=True,requireNoFallback=True,greedy=True,
                folds=5,original="full-0.4.0",offline=True,deviceInputs=0,verifiedLive=False)


def fork(plan,group,pick,folder):
    exe,sha=audit.offline_engine()
    require(sha==plan["challenger"],"Unexpected simulation executable")
    spec=collect.invocation(exe,folder,plan,group)
    spec["engine"]=sha
    label={}
    if pick and pick["expected"]!=pick["alternative"]:
        label[str(group["seed"])]={k:pick[k] for k in ("step","round","count","expected","alternative")}
    spec["settings"]["ARK_OFFLINE_BRANCH"]=json.dumps(label)
    return spec


def forecast(folder,plan,model):
    rows=[]
    for g in plan["groups"]:
        base=folder/"original"/str(g["seed"])
        spec=collect.invocation(ENGINE,base,plan,g)
        audit.match(read(base/"plan.json"),spec,"Control drift")
        obs=context.observe(base)
        rows.append(dict(seed=g["seed"],pick=context.choose(model,obs)))
    return dict(plan=digest(folder/"frozen.json"),model=plan["model"],rows=rows)


def play(folder,spec,allow_resume):
    if allow_resume and folder.exists():
        # Only reuse a finished job with its exact launch contract. Never
        # overwrite a partial run, suppress a failure or select a new seed.
        audit.match(read(folder/"plan.json"),spec,"Foreign run")
    else:
        collect.run(folder,spec)
    terminal=json.loads((folder/"engine.log").read_bytes().splitlines()[-1])
    require(terminal["games"]==4 and terminal["errors"]==0 and terminal["gen"]["errors"]==0,
            "Incomplete paired match")


def run(source,prior,root,folder,jobs,resume):
    plan=freeze(source,prior,root)
    if not resume:
        folder.mkdir(parents=True,exist_ok=False)
        branch.save(folder/"frozen.json",plan)
    audit.match(read(folder/"frozen.json"),plan,"Changed preregistration")
    print("Frozen",digest(folder/"frozen.json"),flush=True)
    def one(g):
        seed=g["seed"]
        path=folder/arm/str(seed)
        spec=(collect.invocation(ENGINE,path,plan,g) if arm=="original" else fork(plan,g,picks[seed],path))
        play(path,spec,resume)
    for arm in ("original","candidate"):
        if arm=="candidate":
            audit.match(freeze(source,prior,root),plan,"Inputs changed after registration")
            predictions=forecast(folder,plan,read(root/"context-model.json"))
            if not (folder/"forecast.json").exists():
                branch.save(folder/"forecast.json",predictions)
            audit.match(read(folder/"forecast.json"),predictions,"Predictions changed")
            picks={r["seed"]:r["pick"] for r in predictions["rows"]}
            print("Locked",digest(folder/"forecast.json"),flush=True)
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            for n,_ in enumerate(pool.map(one,plan["groups"]),1):
                if n%20==0:
                    print(arm,n,flush=True)


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for key in ("source","prior","root","folder"):
        cli.add_argument(key,type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    cli.add_argument("--resume",action="store_true")
    a=cli.parse_args()
    run(a.source.resolve(),a.prior.resolve(),a.root.resolve(),a.folder.resolve(),a.jobs,a.resume)
