"""Short-circuit a masked combat search. All outputs are offline reviews only."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_scout_policy as policy
from ark_scout_collect import audit, digest, expansion, read, require
from ark_policy import Evidence


def shortlist(base, options, battle):
    """Lazy probe access. A single probe regression excludes a board.

    With a perfect baseline no search is needed. Otherwise at least one
    previously failed probe has to become a win. Do not read other previews
    or extrapolate any missing probe for a shortlisted candidate.
    """
    require(len(base)==6 and all(t[1] in (0,1) for t in base),"Missing reference probes")
    lost = [k for k,t in enumerate(base) if not t[1]]
    won = [k for k,t in enumerate(base) if t[1]]
    if not lost:
        return []
    eligible = []
    for j in range(1,options):
        observed = [None]*6
        for k in lost:
            observed[k] = battle(j,k)
        if not any(observed[k][1] for k in lost):
            continue
        for k in won:
            observed[k] = battle(j,k)
            if not observed[k][1]:
                break
        else:
            eligible.append((j,observed))
    return eligible


def pruned(model,obs):
    options = obs["options"]
    seen = set()
    def battle(j,k):
        require((j,k) not in seen,"Duplicate probe")
        seen.add((j,k))
        return options[j]["trials"][k]
    allowed = shortlist(options[0]["trials"],len(options),battle)
    mapping = [0]+[j for j,_ in allowed]
    compact = [options[0]]+[dict(options[j],trials=vals) for j,vals in allowed]
    pick = policy.choose(model,dict(ways=obs["ways"],life=obs["life"],options=compact))
    return mapping[pick["index"]],6+len(seen)


def scenarios(pick,elapsed):
    """Use actual serial probe runtime and synthetic visual and actuation costs."""
    count = pick["ranking"][pick["index"]-1]["moved"] if pick["index"] else 1
    def args(confidence=1., verified=True, conflict=False, duration=2.5*count, **change):
        return dict(dict(own=True,same=True,settled=True,pending_sale=False,sale_required=False,
                    remaining=65.,reserve=12.,elapsed=elapsed,age=.15,
                    evidence=Evidence(confidence,duration,verified,conflict=conflict)),**change)
    return dict(clear=args(),soft=args(.96),tight=args(remaining=20.),mixed=args(.96,remaining=20.),
                weak=args(.949),stale=args(age=1),missing=args(duration=None),noTime=args(remaining=None),
                pending=args(pending_sale=True),unknown=args(pending_sale=None),sale=args(sale_required=True),
                possible=args(sale_required=None),late=args(elapsed=65.),changed=args(same=False),
                noReceipt=args(settled=False),noIdentity=args(verified=False),conflict=args(conflict=True),
                noClock=args(elapsed=None),nonfinite=args(float("nan")),spectator=args(own=False))


def check(root,split,mode):
    folder=root/split
    forecasts=read(folder/"forecast.json")
    games=read(folder/"verified.json")
    model=read(root/"model.json")
    require(forecasts["weights"]==digest(root/"model.json") and forecasts["plan"]==games["plan"] and
            games["split"]==forecasts["split"]==split and model["policy"]==digest(Path(policy.__file__)),
            "Forecast changed")
    totals = Counter()
    examples = []
    for row,f in zip(games["rows"],forecasts["rows"],strict=True):
        require(row["seed"]==f["seed"],"Different case")
        if not f["pick"]:
            require("observation" not in row or row["fallback"],"Missing prediction")
            continue
        obs=row["observation"]
        pick=policy.choose(model,obs)
        audit.match(f["pick"],pick,"Decision mismatch")
        selected,used=pruned(model,obs)
        require(selected==pick["index"],"Pruning changed decision")
        full = 6*len(obs["options"])
        totals.update(eligible=1,full=full,lazy=used)
        if full>6:
            totals.update(searched=1,searchFull=full,searchLazy=used)
        if not selected:
            continue
        results = {}
        for key,args in scenarios(pick,row["us"]/1e6).items():
            status=policy.review(pick,**args)
            if key not in ("clear","tight","soft","mixed"):
                require(status!="review","Unsafe action")
                totals.update(blocked=1)
            elif status=="review":
                totals[key]+=1
            results[key]=status
        examples.append(dict(seed=f["seed"],selected=selected,full=full,lazy=used,results=results))
    result=dict(offline=True,deviceInputs=0,verifiedLive=False,syntheticEvidence=True,
                forecast=digest(folder/"forecast.json"),counts=dict(totals),cases=examples)
    expansion.seal(folder/"risk.json",result,mode)
    print(split,dict(totals))


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("split",choices=("train","development"))
    cli.add_argument("--save",action="store_true")
    args=cli.parse_args()
    check(args.root.resolve(),args.split,"launch" if args.save else "verify")
