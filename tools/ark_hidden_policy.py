"""Seat-zero hidden layout advice. Offline ranking and device eligibility are separate."""
from math import asinh, isfinite, sqrt
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_hidden_features import vector
from ark_policy import action_veto, Evidence, KINDS, number

VERSION = "ark-hidden-1"
HEADS = ["clear", "damage", "timeSaved"]
CONTEXT = ["lp","matesAlive","paired","matesActiveLayers","airWave","antiAir",
           "melee","elites","itemCount","deployed","occupiedCols","occupiedRows"]
SCALES = [10,3,1,2000,1,4,4,5,10,8,5,4]


def inputs(row,i):
    # Signed changes keep the same meaning for a nonzero baseline index.
    base = vector(row,row["expected"])
    alt = vector(row,i)
    x = {k:asinh(alt[k])-asinh(base[k]) for k in sorted(alt) if k not in row["common"]}
    context = {k:base[k]/s for k,s in zip(CONTEXT,SCALES)}
    context.update({k:v for k,v in base.items() if k.startswith(("hidden.","wave.","stage."))})
    for k in ("moved","layerDelta","logitDelta","gains","losses"):
        for key,v in sorted(context.items()):
            x[k+"*"+key] = x[k]*v
    if not all(isfinite(v) for v in x.values()):
        raise ValueError("Bad layout features")
    return x


def estimate(model,row,index):
    x=inputs(row,index)
    if (model["version"]!=VERSION or model["heads"]!=HEADS or model["keys"]!=list(x)
            or model["deployed"] is not False or model["offline"] is not True
            or len(model["folds"])!=5 or len(set(model["cohorts"]))!=5):
        raise ValueError("Unknown model")
    def score(weights):
        if (len(weights)!=len(x) or any(len(w)!=len(HEADS) or not all(map(number,w)) for w in weights)):
            raise ValueError("Bad hidden model weights")
        return [sum(w[j]*v for w,v in zip(weights,x.values())) for j in range(len(HEADS))]
    y=score(model["weights"])
    folds=[score(w)[0] for w in model["folds"]]
    avg=sum(folds)/5
    se=sqrt(.8*sum((v-avg)**2 for v in folds))
    if not all(map(number,y+folds+[se])):
        raise ValueError("Non-finite predictions")
    # Damage and pace cannot substitute for clearing the shared pool.
    robust=min(folds)>0 and y[0]>2*se and y[1]>=0 and model["winningOpenings"]>=3
    return dict(zip(HEADS,y),folds=folds,jackknifeSE=se,robust=robust)


def rank(model,row):
    if row["round"]!=15 or type(row["expected"]) is not int or not 0<=row["expected"]<row["n"]<=5:
        raise ValueError("Wrong decision")
    scores=[estimate(model,row,i) for i in range(row["n"])]
    def pick(indices):
        return max(indices,key=lambda i:(scores[i]["clear"],i==row["expected"]))
    return dict(base=row["expected"], raw=pick(range(row["n"])),
                cautious=pick([row["expected"]]+[i for i,s in enumerate(scores) if s["robust"]]),
                scores=scores)


def advise(model,row,*,own,remaining,ready_reserve,observation,sale_free):
    """No input authority. observation covers all steps including confirmations."""
    if own is not True:
        return dict(decision="stop",reason="unverified-turn")
    if not all(number(s) and s>0 for s in (remaining,ready_reserve)):
        return dict(decision="stop",reason="clock")
    if remaining<=ready_reserve:
        return dict(decision="hold",reason="reserve")
    if sale_free is not True:
        return dict(decision="hold",reason="sale-risk")
    reason=action_veto(KINDS.index("field"),observation,slack=remaining-ready_reserve)
    if reason:
        return dict(decision="hold",reason=reason)
    if not isinstance(observation,Evidence) or observation.identity_verified is not True:
        return dict(decision="hold",reason="unverified-roster")
    choice=rank(model,row)
    if choice["base"]==choice["cautious"]:
        return dict(decision="hold",reason="no-supported-gain")
    return dict(decision="review",index=choice["cautious"])
