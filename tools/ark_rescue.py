"""Spend one shared losing fight per alternative before completing one layout.

The first pass ranks actions by a paired change in outcome from training.
The second pass applies the frozen full-evidence policy to the finalist.
Only a later caller can adjudicate the screen and remaining clock.
"""
from math import fsum
from ark_policy import number
import ark_scout_policy as full

VERSION = "ark-rescue-1"
TERMS = ("rescue","progress","ownDamage","improved","worse","rescueWithWins","rescueNoWins")
REGULARIZATION = 1.5
LOSS_COST = 1.25


def check(t):
    if (not isinstance(t,(tuple,list)) or len(t)!=4 or not all(number(x) for x in t)
            or not 0<=t[0] or t[1] not in (0.,1.) or not 0<=t[2] or t[3]<0):
        raise ValueError("Invalid fight")
    return tuple(t)


def near_win(original):
    """Pick the most advanced original loss without reading any alternative."""
    if len(original)!=6:
        raise ValueError("Incomplete original")
    return max((i for i,t in enumerate(original) if not check(t)[1]),
               key=lambda i:original[i][0],default=None)


def features(original, trial):
    i = near_win(original)
    if i is None:
        raise ValueError("No failed fight")
    a,b = original[i],check(trial)
    progress = min(1.5,b[0])-min(1.5,a[0])
    wins = sum(t[1] for t in original)/6
    return [b[1],progress,b[2]-a[2],max(0.,progress),min(0.,progress),
            b[1]*wins,b[1]*int(wins==0)]


def values(weights, x):
    if (len(weights)!=len(TERMS) or len(x)!=len(TERMS)
            or not all(len(pair)==2 and all(number(v) for v in pair) for pair in weights)
            or not all(map(number,x))):
        raise ValueError("Invalid rescue weights")
    save,loss = [fsum(a*pair[h] for a,pair in zip(x,weights)) for h in (0,1)]
    return max(0.,save)-LOSS_COST*max(0.,loss)


def fit(rows):
    import numpy as np
    examples, labels, mass = [], [], []
    saves,losses = 0,0
    seen = set()
    for r in rows:
        if r["seed"] in seen or r["fallback"] or r.get("observation") and "labels" not in r:
            raise ValueError("Repeated, fallback or unlabelled opening")
        seen.add(r["seed"])
        obs = r.get("observation")
        if not obs:
            continue
        options = obs["options"]
        outcomes = r["labels"]
        if (len(outcomes)!=len(options) or options[0]["kind"]!="keep"
                or any(t["index"]!=i or type(t["victory"]) is not bool for i,t in enumerate(outcomes))
                or outcomes[0]["victory"] is not r["hcl"]):
            raise ValueError("Mismatched intervention")
        original = options[0]["trials"]
        probe = near_win(original)
        singles = [i for i,a in enumerate(options) if a["kind"]=="single"]
        if not singles:
            continue
        if probe is None or len(singles)>4 or any(options[i]["moved"]!=1 for i in singles):
            raise ValueError("Invalid single-unit trials")
        effects = [int(outcomes[i]["victory"])-int(r["hcl"]) for i in singles]
        saves += int(1 in effects)
        losses += int(-1 in effects)
        for i,y in zip(singles,effects):
            examples.append(features(original,options[i]["trials"][probe]))
            labels.append([max(y,0),max(-y,0)])
            mass.append(1./len(singles))
    if not saves or not losses:
        raise ValueError("Need positive and negative outcomes")
    x = np.array(examples)
    xt = x.T*np.array(mass)
    weights = np.linalg.solve(xt@x+np.eye(len(TERMS))*REGULARIZATION,xt@np.array(labels))
    return dict(weights=weights.tolist(),terms=list(TERMS),version=VERSION,
                offline=True,deployed=False,saves=saves,losses=losses,
                openings=round(fsum(mass)),pairs=len(mass),regularization=REGULARIZATION,
                lossCost=LOSS_COST)


def rank(model,original,probes,*,direct=False):
    if (model.get("version")!=VERSION or model.get("terms")!=list(TERMS)
            or model.get("offline") is not True or model.get("deployed") is not False
            or model.get("regularization")!=REGULARIZATION or model.get("lossCost")!=LOSS_COST
            or not 1<=len(probes)<=4):
        raise ValueError("Unknown rescue model")
    # The diagnostic chooses the largest instant progress in that one fight.
    def key(i):
        x = features(original,probes[i])
        return ((x[0],x[1]) if direct else (values(model["weights"],x),),-i)
    return max(probes,key=key)


def select(model,confirmer,ways,candidates,fight,*,direct=False):
    """Only access previews through fight(index, context). No outcome argument."""
    if type(ways) is not int or ways not in (1,2,4,6) or type(direct) is not bool:
        raise ValueError("Unknown scenario")
    if (not isinstance(candidates,list) or len(candidates)>4
            or any(type(i) is not int or not 1<=i<=10 for i in candidates)
            or sorted(set(candidates))!=candidates):
        raise ValueError("Invalid proposal indices")
    original = [check(fight(0,k)) for k in range(6)]
    probe = near_win(original)
    result = dict(index=0,finalist=0,probe=probe,cost=6)
    if probe is None or not candidates:
        return result
    trials = {i:check(fight(i,probe)) for i in candidates}
    j = rank(model,original,trials,direct=direct)
    # Ignore all other proposals and do not charge the shared probe twice.
    chosen = [trials[j] if k==probe else check(fight(j,k)) for k in range(6)]
    obs = dict(ways=ways,options=[dict(kind="keep",moved=0,trials=original),
                                  dict(kind="single",moved=1,trials=chosen)])
    approved = full.choose(confirmer,obs)["index"]
    return dict(index=j if approved else 0,finalist=j,probe=probe,cost=11+len(candidates))
