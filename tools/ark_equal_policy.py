"""Estimate the effect of a same-price R10 buy. Offline comparisons only.

Train on one four-seat result per opening for each action. Conditional forced
purchases are paired interventions, never on-policy samples. An excluded team
has no influence on its scaler, coefficients, support or vote thresholds.
"""
from math import fsum, isfinite

from ark_equal_features import INPUTS
from ark_move_policy import GROUPS, _fit, probabilities
from ark_own_experiment import require

VERSION = "ark-equal-1"
RULE = dict(ridge=16.,dropMain=.25,last=.1,resold=.02,minimum=3,
            voteShare=.75,comparison="strictlyPositive",reserveSlots=2)
AUX = ("main","last","sold")
FLAGS = dict(offline=True,trainingOnly=True,deployed=False,deviceInputs=0,independent=False,
             verifiedLive=False)


def _number(v):
    return type(v) in (float,int) and isfinite(v) and abs(v)<1e7


def _features(x):
    require(type(x) is list and len(x)==len(INPUTS) and all(map(_number,x)),"Invalid pre-decision vector")
    return x


def subset(rows,exclude=()):
    wanted = set(GROUPS)-set(exclude)
    require(len(wanted)>=3 and set(exclude)<=set(GROUPS),"Unsupported holdout")
    seen,groups = set(),set()
    train = []
    for row in rows:
        group = row["cohort"]
        require(group in GROUPS and type(row["seed"]) is int and row["seed"] not in seen,
                "Repeated training opening or unknown group")
        seen.add(row["seed"])
        if group in wanted:
            groups.add(group)
            impact = row["effects"]
            require(all(type(impact[k]) is int and abs(impact[k])<=1 for k in ("hidden","main","sold"))
                    and type(impact["last"]) is int,"Invalid paired effect")
            train.append((group,_features(row["x"]),impact))
    require(groups==wanted,"Missing cohort")
    return train


def fit(rows,exclude=()):
    import numpy as np
    train = subset(rows,exclude)
    gains = sum(y["hidden"]>0 for _,_,y in train)
    losses = sum(y["hidden"]<0 for _,_,y in train)
    model = dict(exclude=sorted(exclude),games=len(train),gains=gains,losses=losses)
    if not gains or not losses:
        return dict(model,net=None,aux=None)
    net = _fit([(group,[(x,y["hidden"])]) for group,x,y in train])
    matrix = np.asarray([x for _,x,_ in train],dtype=float)
    z = np.clip((matrix-net["means"])*net["scale"],-3.,3.)
    z = np.column_stack([np.ones(len(z)),z])
    y = np.asarray([[effect[k] for k in AUX] for _,_,effect in train],dtype=float)
    reg = np.diag([0.]+[RULE["ridge"]]*len(INPUTS))
    coef = np.linalg.solve(z.T@z+reg,z.T@y)
    return dict(model,net=net,aux=coef.T.tolist())


def ensemble(rows,held=None):
    require(held is None or held in GROUPS,"Unknown excluded cohort")
    excluded = [] if held is None else [held]
    return dict(**FLAGS,version=VERSION,inputs=list(INPUTS),rule=RULE.copy(),held=held,
                full=fit(rows,excluded),votes={g:fit(rows,[*excluded,g]) for g in GROUPS if g!=held})


def _score(model,x,exclude):
    require(model["exclude"]==sorted(exclude) and all(type(model[k]) is int and model[k]>=0
            for k in ("gains","losses","games")) and model["gains"]+model["losses"]<=model["games"],
            "Invalid support")
    if min(model["gains"],model["losses"])==0:
        return None
    net = model["net"]
    require(all(net[k]==model[k] for k in ("games","gains","losses")),"Changed model support")
    gain,loss = probabilities(net,x)
    z = [1.]+[max(-3.,min(3.,(v-u)*s)) for v,u,s in zip(x,net["means"],net["scale"],strict=True)]
    aux = {}
    for name,w in zip(AUX,model["aux"],strict=True):
        require(all(map(_number,w)),"Invalid risk weights")
        aux[name] = fsum(a*b for a,b in zip(z,w,strict=True))
    # Risk penalties are hypotheses, not measured real-world error probabilities.
    risk = (RULE["dropMain"]*max(0.,-aux["main"])+RULE["last"]*max(0.,aux["last"])
            +RULE["resold"]*max(0.,aux["sold"]))
    return dict(gain=gain,loss=loss,delta=gain-loss,penalty=risk,**aux)


def predict(model,x):
    _features(x)
    held = model["held"]
    require((held is None or held in GROUPS) and model["version"]==VERSION and
            model["inputs"]==list(INPUTS) and model["rule"]==RULE and
            all(model[k] is v for k,v in FLAGS.items()) and set(model["votes"])==set(GROUPS)-{held},
            "Unexpected equal-price policy")
    missing = [] if held is None else [held]
    net = model["full"]
    full = _score(net,x,missing)
    votes = [_score(row,x,[*missing,g]) for g,row in model["votes"].items()]
    if full is None:
        return None
    evidence = min(min(t["gains"],t["losses"]) for t in [net,*model["votes"].values()])
    return dict(**full,support=evidence,votes=sum(bool(y and y["delta"]>y["penalty"]) for y in votes),
                total=len(votes))


def select(pred,gate):
    """A score can only suggest a different purchase after an independent veto check."""
    if gate["status"]!="eligible":
        return dict(change=False,reason="veto")
    if pred is None or pred["support"]<RULE["minimum"]:
        return dict(change=False,reason="support")
    if pred["votes"]<RULE["voteShare"]*pred["total"]:
        return dict(change=False,reason="votes")
    cost = gate["cost"]
    require(all(_number(k) for k in (pred["delta"],pred["penalty"],cost)) and
            cost>=0 and pred["penalty"]>=0,"Invalid penalty")
    utility = pred["delta"]-pred["penalty"]-cost
    return dict(change=utility>0,reason="review" if utility>0 else "cost",utility=utility)
