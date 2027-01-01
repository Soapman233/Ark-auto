"""Complete first-swap coverage of the existing 400 training openings, without sampling by result."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_hidden_swap as swap
from ark_hidden_swap import audit, branch, collect, digest, read, require
import ark_swap_value as value

RESERVED = "d23aa8a3dee8851208ea653958b732ed9704715f5b8e491ffaae95e56a0b8897"


def schedule(source, prior):
    """Reconstruct two legal alternatives from the half precision pre-choice scores."""
    train = prior/"train"
    frozen = collect.freeze(source,"train")
    audit.match(read(train/"frozen.json"),frozen,"Different controls")
    prior_plan = read(prior/"swap/frozen.json")
    audit.match(swap.sample(source,train),prior_plan["groups"],"Wrong first curriculum")
    used = {g["seed"]:g for g in prior_plan["groups"]}
    engine = collect.build(verify=True)
    result = {"wins":[], "early":[], "matched":[], "absent":[]}
    reserved = []
    for g in frozen["groups"]:
        seed = g["seed"]
        folder = train/str(seed)
        audit.match(read(folder/"plan.json"),collect.invocation(engine,folder,frozen,g),"Control drift")
        audit.check_log(folder,1)
        games, outcome = branch.team(read(folder/"games.json")["games"],seed)
        obs = value.extract(folder)
        records = [r for r in games[0]["real"].get("sw",[]) if r["r"]==13 and r["k"]==0 and r["n"]>=2]
        require(len(records)==int(obs is not None),"Unaccounted swap")
        if obs is None:
            result["absent"].append(seed)
            continue
        arms = swap.options(obs["scores"],[r[134] for r in obs["rows"]],obs["expected"])
        group = dict(**g,step=obs["step"],round=13,count=obs["count"],expected=obs["expected"],
                     arms=arms,baseline=outcome["hcl"])
        if seed in used:
            for k in ("step","round","count","expected","baseline","cohort"):
                require(group[k]==used[seed][k],"Wrong prior intervention")
            result["matched"].append(group)
        elif outcome["hcl"]:
            reserved.append(dict(seed=seed,cohort=g["cohort"],step=obs["step"],expected=obs["expected"],
                                 n=obs["count"],**arms))
            result["wins"].append(group)
        else:
            require(not outcome["hid"],"Missing hidden loss")
            result["early"].append(group)
    record = dict(source=digest(train/"frozen.json"),excluded=digest(prior/"swap/frozen.json"),prior="1b97096",
                  trainingOnly=True,selectedOnOutcome=True,baselineHiddenWin=True,development=False,heldout=False,
                  deviceInputs=0,proposedOnly=True,groups=reserved)
    if (prior/"next-swap-wins.json").exists():
        audit.match(read(prior/"next-swap-wins.json"),record,"Reserved openings changed")
        require(digest(prior/"next-swap-wins.json")==RESERVED,"Wrong reserved manifest")
    require([len(result[k]) for k in ("wins","early","matched","absent")]==[353,5,30,12],"Incomplete controls")
    return result


def tasks(groups):
    return [(g,i) for g in groups for i in sorted(set(g["arms"].values()))]


def execute(source,prior,out,part,jobs,launch):
    groups = schedule(source,prior)[part]
    engine,sha = audit.offline_engine()
    batch = tasks(groups)
    require(part!="wins" or len(batch)==608,"Unexpected number of alternatives")
    plan = dict(groups=groups,part=part,engine=sha,control=digest(prior/"train/frozen.json"),
                script=digest(Path(__file__)),swap=digest(Path(swap.__file__)),value=digest(Path(value.__file__)),
                trainingOnly=True,selectedOnOutcome=True,offline=True,deviceInputs=0,verifiedLive=False)
    if launch:
        out.mkdir(parents=True,exist_ok=False)
        branch.save(out/"frozen.json",plan)
    audit.match(read(out/"frozen.json"),plan,"Trial drift")
    print(part,len(groups),len(batch),digest(out/"frozen.json"),flush=True)

    def play(t):
        g,i = t
        try:
            return swap.one(prior/"train",out,engine,sha,g,i,launch)
        except ValueError as e:
            # A layout fallback is not a loss label. Keep the entire opening
            # out of fitting if either alternative used the fallback.
            folder = out/(str(g["seed"])+"-"+str(i))
            end = json.loads((folder/"engine.log").read_bytes().splitlines()[-1])
            gen = end["gen"]
            if not (str(e)=="Invalid branch" and end["games"]==4 and end["errors"]==gen["errors"]==0
                    and gen["fallback"]>0 and gen["applied"]+gen["fallback"]==gen["picks"]):
                raise
            return dict(seed=g["seed"],index=i,quarantine="layout-fallback")

    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for n,row in enumerate(pool.map(play,batch),1):
            rows.append(row)
            if n%25==0:
                print(n,flush=True)
    quarantine=sorted({x["seed"] for x in rows if "quarantine" in x})
    report=dict(plan=digest(out/"frozen.json"),quarantine=quarantine,results=rows)
    if launch:
        branch.save(out/"report.json",report)
    audit.match(read(out/"report.json"),report,"Different settlement")
    print("Validated",len(rows),"quarantine",quarantine,flush=True)
    return report


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for name in ("source","prior","out"):
        cli.add_argument(name,type=Path)
    cli.add_argument("part",choices=("wins","early"))
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    cli.add_argument("--launch",action="store_true")
    a=cli.parse_args()
    execute(a.source.resolve(),a.prior.resolve(),a.out.resolve(),a.part,a.jobs,a.launch)
