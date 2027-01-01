"""Fixed-size, unseen paired games. Do not inspect scores until all pairs are collected."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_early_dev as dev
from ark_early_dev import audit,branch,digest,early,expansion,fit,point,policy,read,replay,require
from ark_hidden_collect import ENGINE
from ark_early_point import collect

FIRST, PER_TEAM = 131980000, 100
WEIGHTS = "d81dc85d93dfa50a524e73c072fd8af29d66bf6ff0e2714325089f6aa92f8b9a"


def schedule(cfg):
    teams = list(branch.ref.COHORTS)
    earlier = expansion.prior
    used = cfg["reserved"]+[[cfg["start"],cfg["blocks"]*cfg["size"]],[audit.ARCHIVE_FIRST,128],
            [collect.previous.FIRST,len(collect.previous.schedule(cfg))],
            [collect.expansion.FIRST,len(collect.expansion.schedule(cfg))],
            [earlier.FIRST,len(earlier.schedule(cfg))],[expansion.FIRST,5*expansion.PER_TEAM]]
    used.extend([first,5*size] for first,size in collect.SPLITS.values())
    require(teams==cfg["cohorts"][:5] and len(teams)==5 and
            all(start+n<=FIRST or FIRST+5*PER_TEAM<=start for start,n in used),"Reserved opening")
    return [dict(seed=FIRST+5*j+i,block=i,cohort=team)
            for j in range(PER_TEAM) for i,team in enumerate(teams)]


def freeze(source,batch):
    cfg,_ = audit.split_plan(source/"config.json",audit.COHORT_FIRST,audit.COHORT_CONFIG)
    base = collect.freeze(source,"train")
    groups = schedule(cfg)
    model = read(batch/"early-model.json")
    require(digest(batch/"early-model.json")==WEIGHTS and model["sources"]==fit.sources(batch),
            "Changed policy or labels")
    require(all("ECON_COOP_NETS" not in v and not any(k.startswith("ARK_") for k in v)
                for v in base["banks"].values()),"Unexpected intervention")
    require(model["heads"]["retain"][0]["all"]["gain"][0]<policy.RULE["minRecoveries"],
            "This challenger only supports one changed decision")
    return dict(groups=groups,banks=base["banks"],networks=base["networks"],model=WEIGHTS,
                engine=digest(ENGINE),challenger=audit.offline_engine()[1],script=digest(Path(__file__)),
                primary="hcl",unit="opening",secondary=["win","hid","R14 distinct deployed court cores"],
                baseline="full-0.4.0",decision="first qualifying R10-11 refresh, choose(), no synthetic execution costs",
                seat=0,greedy=True,offline=True,deviceInputs=0,verifiedLive=False,
                interval="paired exact marginal binomial limits with Bonferroni correction",
                requirePositiveLower95=True,requireNoMainRegression=True,requireNoFallback=True,
                requireNoEntryRegression=True,requireChangedOutcome=True,independent=True)


def specs(folder,plan,g,q,arm):
    home = folder/"original"/str(g["seed"])
    control = collect.invocation(ENGINE,home,plan,g)
    dst = folder/"candidate"/str(g["seed"])
    exe,sha = audit.offline_engine()
    require(sha==plan["challenger"] and arm in ("refresh","buy","end"),"Unexpected intervention")
    if arm=="refresh":
        spec = collect.invocation(exe,dst,plan,g)
        spec["engine"] = sha
        spec["settings"]["ARK_OFFLINE_BRANCH"] = json.dumps({})
        label = None
    else:
        label = point.label(q,point.pick(q,arm))
        spec = early.pairs.spec_for(home,dst,label,exe,sha)
    return home,control,dst,spec,label


def forecast(folder,plan,model):
    rows = []
    for g in plan["groups"]:
        src = folder/"original"/str(g["seed"])
        audit.match(read(src/"plan.json"),collect.invocation(ENGINE,src,plan,g),"Wrong control")
        q = point.first(src)
        if q is not None:
            q = dict(**g,**q)
        decision = policy.choose(model,policy.observation(q)) if q else None
        rows.append(dict(seed=g["seed"],q=q,decision=decision,arm=decision["arm"] if q else "refresh"))
    return dict(rows=rows,plan=digest(folder/"frozen.json"),weights=WEIGHTS)


def run(source,batch,mode,jobs):
    folder = batch/"independent"
    plan = freeze(source,batch)
    if mode=="launch":
        folder.mkdir(parents=True,exist_ok=False)
    expansion.seal(folder/"frozen.json",plan,mode)
    def play(path,spec,label=None):
        if mode=="launch" or (mode=="resume" and not path.exists()):
            collect.run(path,spec)
        audit.match(read(path/"plan.json"),spec,"Replay settings changed")
        audit.check_log(path,1,label)
    def original(g):
        src = folder/"original"/str(g["seed"])
        play(src,collect.invocation(ENGINE,src,plan,g))
    def candidate(pair):
        g,row = pair
        _,_,dst,spec,label = specs(folder,plan,g,row["q"],row["arm"])
        play(dst,spec,label)
    def poolrun(name,fn,items):
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            for n,_ in enumerate(pool.map(fn,items),1):
                if n%25==0:
                    print(name,n,flush=True)
    poolrun("Original",original,plan["groups"])
    predicted = forecast(folder,plan,read(batch/"early-model.json"))
    expansion.seal(folder/"forecast.json",predicted,mode)
    poolrun("Candidate",candidate,zip(plan["groups"],predicted["rows"],strict=True))


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("batch",type=Path)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--launch",action="store_true")
    group.add_argument("--resume",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=6)
    args = cli.parse_args()
    run(args.source.resolve(),args.batch.resolve(),
        "launch" if args.launch else "resume" if args.resume else "verify",args.jobs)
