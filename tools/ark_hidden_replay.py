"""From opening, rerun every development choice the unguarded layout ranker changed."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_hidden_audit import audit, branch, build, collect, digest, raw, read, recheck, require
from ark_hidden_train import features, policy, provenance


def freeze(root,source):
    data=root/"development"
    plan=collect.freeze(source,"development")
    audit.match(read(data/"frozen.json"),plan,"Expected frozen development set")
    model=read(root/"layout-model.json")
    sha=digest(root/"layout-model.json")
    require(model["source"]==provenance(root/"train") and sha==read(root/"train-report.json")["model"],
            "Development requires a frozen training model")
    engine=build(verify=True)
    picks=[]
    # Do not open any development game outcomes or any fork results here.
    for group in plan["groups"]:
        folder=data/str(group["seed"])
        audit.match(read(folder/"plan.json"),collect.invocation(engine,folder,plan,group),"Wrong base")
        row=features.extract(folder)
        if row:
            r=policy.rank(model,row)
            if r["raw"]!=r["base"]:
                picks.append(dict(seed=group["seed"],base=r["base"],raw=r["raw"],step=row["step"]))
    return dict(model=sha,plan=digest(data/"frozen.json"),picks=picks,code=digest(Path(__file__)),
                audit=digest(Path(__file__).with_name("ark_hidden_audit.py")),
                offline=True,verifiedLive=False,deviceInputs=0)


def run(root,source,dst,jobs,launch):
    plan=freeze(root,source)
    data=root/"development"
    engine,sha=audit.offline_engine()
    if launch:
        dst.mkdir(parents=True,exist_ok=False)
        branch.save(dst/"choices.json",plan)
    audit.match(read(dst/"choices.json"),plan,"Changed picks")
    def one(p):
        seed=p["seed"]
        folder=data/str(seed)
        audit.check_log(folder,1)
        sample,=raw(folder,b"ARK_HIDDEN ")
        require(sample["chosen"]==p["base"],"Different original layout")
        case=dict(seed=seed,decision=features.extract(folder))
        # Reuse already checked full replays, without scoring them twice.
        earlier=root/"development-recheck"
        reused=(earlier/(str(seed)+"-"+str(p["raw"]))).is_dir()
        checked=recheck(data,earlier if reused else dst,engine,sha,case,p["raw"],launch and not reused)
        return dict(checked,reused=reused,baseline=sample["options"][p["base"]]["victory"])
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows=list(pool.map(one,plan["picks"]))
    totals=read(root/"development-report.json")["totals"]
    wins=sum(r["hcl"] and not r["baseline"] for r in rows)
    losses=sum(r["baseline"] and not r["hcl"] for r in rows)
    require(len(rows)==totals["rawChanged"] and wins==totals["rawWon"] and losses==totals["rawLost"],
            "Full games disagree with cloned boss rounds")
    report=dict(plan=digest(dst/"choices.json"),completed=len(rows),reused=sum(r["reused"] for r in rows),
                wins=wins,losses=losses,rows=rows,independentBenchmark=False)
    if launch:
        branch.save(dst/"report.json",report)
    audit.match(read(dst/"report.json"),report,"Replay drift")
    print(len(rows),"confirmed",wins,"recovered",losses,"lost")


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("root",type=Path)
    cli.add_argument("dst",type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    cli.add_argument("--launch",action="store_true")
    a=cli.parse_args()
    run(a.root.resolve(),a.source.resolve(),a.dst.resolve(),a.jobs,a.launch)
