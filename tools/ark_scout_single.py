"""Pre-register and replay the single-operator ablation without refitting."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_scout_audit as check
import ark_scout_policy as policy
import ark_scout_review as review
from ark_scout_budget import pruned
from ark_scout_collect import audit, build, digest, expansion, frozen, play, read, require


def restrict(model,obs):
    indices = [0]+[i for i,v in enumerate(obs["options"]) if v["kind"]=="single"]
    require(len(indices)<=5 and all(obs["options"][i]["moved"]==1 for i in indices[1:]),
            "Only four direct moves")
    compact = dict(obs,options=[obs["options"][i] for i in indices])
    pick = policy.choose(model,compact)
    slot,cost = pruned(model,compact)
    require(slot==pick["index"],"Pruning changed action")
    return dict(index=indices[slot],probes=cost,unpruned=6*len(indices))


def freeze(source,root,mode):
    plan = frozen(source,"development",build(verify=True))
    model = read(root/"model.json")
    require(model["policy"]==digest(Path(policy.__file__)) and model["labels"]==digest(root/"train/verified.json"),
            "Changed model")
    rows = read(root/"train/verified.json")["rows"]
    summary = dict(n=len(rows),gains=0,losses=0,changed=0,probes=0,unpruned=0,search=0)
    for row in rows:
        if row.get("observation") and not row["fallback"]:
            alt=restrict(model,row["observation"])
            label=row["labels"][alt["index"]]
            summary["changed"]+=int(bool(alt["index"]))
            summary["probes"]+=alt["probes"]
            summary["unpruned"]+=alt["unpruned"]
            if len(row["labels"])>1:
                summary["search"]+=alt["probes"]
            summary["gains"]+=int(not row["hcl"] and label["victory"])
            summary["losses"]+=int(row["hcl"] and not label["victory"])
    out=dict(primary=False,offline=True,deviceInputs=0,deployed=False,training=summary,
             weights=digest(root/"model.json"),plan=plan,runner=digest(Path(__file__)))
    expansion.seal(root/"single.json",out,mode)
    print(summary,flush=True)
    return model,plan


def predict(source,root,mode):
    model,plan=freeze(source,root,"verify")
    folder=root/"development"
    audit.match(read(folder/"frozen.json"),plan,"New development inputs")
    checked=read(folder/"checked.json")
    require(checked["plan"]==digest(folder/"frozen.json"),"Wrong checked plan")
    forecasts=[]
    for g in plan["groups"]:
        obs=check.observation(folder/str(g["seed"]))
        pick=restrict(model,obs) if obs and g["seed"] not in checked["quarantined"] else None
        forecasts.append(dict(**g,pick=pick))
    expansion.seal(folder/"single-forecast.json",
                   dict(plan=digest(root/"single.json"),rows=forecasts),mode)
    return plan,forecasts


def run(source,root,mode,jobs):
    plan,pred = predict(source,root,mode)
    folder=root/"development"
    engine=build(verify=True)
    rows=read(folder/"verified.json")["rows"]
    other=read(folder/"forecast.json")
    require(other["plan"]==digest(folder/"frozen.json") and other["weights"]==digest(root/"model.json"),
            "Unbound wider search")
    tasks=[
        dict(group=g,index=p["pick"]["index"]) for g,p in zip(plan["groups"],pred,strict=True)
        if p["pick"] and p["pick"]["index"]]
    saved=review.schedule(rows,other["rows"],"development")
    def one(t):
        g,i=t["group"],t["index"]
        mode0="verify" if t in saved else mode
        home=folder/("replay" if t in saved else "single")/(str(g["seed"])+"-"+str(i))
        require(not play(engine,home,plan,g,mode0,i),"Layout fallback")
        return (g["seed"],i),check.case(home,engine,plan,g,prior=folder/str(g["seed"]),action=i)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results=dict(pool.map(one,tasks))
    result=review.summarize(rows,pred,results,"index")
    # These replays use the full engine to verify decision equality. Do not
    # attribute full-search latency to a pruned implementation.
    del result["probesMs"],result["searchMs"]
    result.update(prediction=digest(folder/"single-forecast.json"),offline=True,deviceInputs=0,
                  reused=sum(t in saved for t in tasks),additional=sum(t not in saved for t in tasks),
                  proposedProbes=sum(p["pick"]["probes"] for p in pred if p["pick"]),
                  unpruned=sum(p["pick"]["unpruned"] for p in pred if p["pick"]))
    expansion.seal(folder/"single-result.json",result,mode)
    print(result["overall"],len(result["changes"]),result["additional"],flush=True)


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("root",type=Path)
    cli.add_argument("stage",choices=["freeze","predict","evaluate"])
    cli.add_argument("--save",action="store_true")
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=3)
    args=cli.parse_args()
    command={"freeze":freeze,"predict":predict,"evaluate":run}[args.stage]
    command(args.source.resolve(),args.root.resolve(),"launch" if args.save else "verify",
            **(dict(jobs=args.jobs) if args.stage=="evaluate" else {}))
