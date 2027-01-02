"""Own-board incremental move value after a confirmed original formation.

The model estimates gains and losses against staying put. This offline
interface returns advice only. A confidence score is a risk proxy and
must never be interpreted as a calibrated probability of a correct drag.
"""
from dataclasses import dataclass
from math import exp, fsum, isfinite

from ark_own_board import features as describe
from ark_personal import validate
from ark_rescue_window import SCORES
from desktop_clock import PrepClock
from desktop_facing import pc_blind_tiles

VERSION = "ark-move-1"
GROUPS = ("standard","sargon","ursus","iberia","yan")
INPUTS = ("elite","tier","summoner","turn","front","center","dr","dc","towardCenter",
          "nearbyChange","isolationChange","facingChange","ownerDistanceChange","occupied",
          "eliteShare","tokens","spread","coreCoverage")
L2 = 1.0
MIN_SUPPORT = 3
STAGES = frozenset(f"act3autochess_m{i:02d}" for i in (1,2,3,4,5,6,9,10,11,12))


def _cell(piece):
    return tuple(map(int,piece[1].split(",")))


def moved(base,target):
    validate(base,target)
    before = {p[0]:p for p in base}
    change, = [p for p in target if p!=before[p[0]]]
    return before[change[0]],change


def features(base,target):
    old,new = moved(base,target)
    r,c = _cell(old)
    row,col = _cell(new)
    a,b = describe(base),describe(target)
    return [float(old[4].endswith("_b")),int(old[4].split("_")[2])/6,
            float(any(p[5]==old[0] for p in base)),float(old[2]!=new[2]),
            (r-9)/3,abs(c-6)/4,(row-r)/3,(col-c)/8,(abs(c-6)-abs(col-6))/4,
            *[b[i]-a[i] for i in (14,15,19,9)],a[0],a[4],a[7],a[12]+a[13],a[16]]


def _fit(games):
    """Tied outcome is the reference class. Total training weight per opening is one."""
    import numpy as np
    X,Y,W = [],[],[]
    gains = losses = 0
    for group,choices in games:
        gains += any(y==1 for x,y in choices)
        losses += any(y==-1 for x,y in choices)
        for x,y in choices:
            X.append(x)
            Y.append([int(y==1),int(y==-1)])
            W.append(1./len(choices))
    if not gains or not losses:
        raise ValueError("Need both improving and harmful moves")
    x = np.asarray(X,dtype=float)
    y = np.asarray(Y,dtype=float)
    weight = np.asarray(W)
    mu = np.average(x,axis=0,weights=weight)
    sd = np.sqrt(np.average((x-mu)**2,axis=0,weights=weight))
    scale = np.divide(1.,sd,out=np.zeros_like(sd),where=sd>1e-8)
    z = np.column_stack([np.ones(len(x)),np.clip((x-mu)*scale,-3.,3.)])
    d = z.shape[1]
    w = np.zeros((2,d))
    reg = np.diag([0.]+[L2]*(d-1))
    for _ in range(80):
        logits = z @ w.T
        high = np.maximum(0,logits.max(axis=1))
        u = np.exp(logits-high[:,None])
        p = u/(np.exp(-high)+u.sum(axis=1))[:,None]
        grad = ((p-y)*weight[:,None]).T @ z + w @ reg
        hess = np.block([[(z.T*(weight*p[:,i]*(float(i==j)-p[:,j]))) @ z +
                          (reg if i==j else 0) for j in range(2)] for i in range(2)])
        delta = np.linalg.solve(hess,grad.ravel()).reshape(2,d)
        # A bounded Newton step avoids overshooting on rare-event, almost
        # perfectly separated folds, including when there are very few saves.
        w -= delta/max(1.,float(abs(delta).max())/2.)
        if float(abs(delta).max())<1e-9:
            break
    else:
        raise ArithmeticError("Move fit did not converge")
    return dict(means=mu.tolist(),scale=scale.tolist(),coef=w.tolist(),gains=gains,
                losses=losses,games=len(games),actions=len(X))


def fit(rows):
    data = []
    seen = set()
    for row in rows:
        if row["seed"] in seen or row["cohort"] not in GROUPS:
            raise ValueError("Duplicate opening or unknown team")
        seen.add(row["seed"])
        if "boards" not in row or len(row["boards"])<=1:
            continue
        boards, values = row["boards"],row["targets"]
        if values[0] is not row["hcl"] or any(type(y) is not bool for y in values):
            raise ValueError("Wrong victory label")
        data.append((row["cohort"],[(features(boards[0],target),int(y)-int(values[0]))
                    for target,y in zip(boards[1:],values[1:],strict=True)]))
    if {g for g,_ in data}!=set(GROUPS):
        raise ValueError("Missing cohort")
    return dict(version=VERSION,inputs=list(INPUTS),penalty=L2,offline=True,deployed=False,
                full=_fit(data),folds={k:_fit([v for v in data if v[0]!=k]) for k in GROUPS})


def _number(x):
    return type(x) in (float,int) and isfinite(x) and abs(x)<1e8


def probabilities(net, x):
    if (len(net["coef"])!=2 or any(not _number(v) or v<0 for v in net["scale"])
            or not all(map(_number,net["means"]))):
        raise ValueError("Bad normalizer")
    z = [1.]+[min(3.,max(-3.,(a-m)*s)) for a,m,s in zip(x,net["means"],net["scale"],strict=True)]
    def dot(row):
        if not all(map(_number,row)):
            raise ValueError("Bad weights")
        return fsum(a*b for a,b in zip(z,row,strict=True))
    gain,loss = map(dot,net["coef"])
    peak = max(0.,gain,loss)
    g,l = exp(gain-peak),exp(loss-peak)
    total = exp(-peak)+g+l
    return g/total,l/total


def predict(model,base,target):
    if (model["version"]!=VERSION or model["inputs"]!=list(INPUTS)
            or not _number(model["penalty"]) or model["penalty"]!=L2
            or model["offline"] is not True or model["deployed"] is not False
            or set(model["folds"])!=set(GROUPS)):
        raise ValueError("Unknown model")
    x = features(base,target)
    gain,loss = probabilities(model["full"],x)
    folds = [probabilities(model["folds"][k],x) for k in GROUPS]
    support = [model["full"]["gains"],*(n["gains"] for n in model["folds"].values())]
    if any(type(n) is not int or n<0 for n in support):
        raise ValueError("Invalid support")
    return dict(gain=gain,loss=loss,delta=gain-loss,votes=sum(g>l for g,l in folds),
                support=min(support))


@dataclass(frozen=True)
class Frame:
    stage: str
    side: str
    device: str
    own: bool
    same: bool
    confirmed: bool
    unresolved_sale: bool
    sale_required: bool
    conflict: bool
    scores: dict
    initial_ms: int
    elapsed_ms: int
    hud_ms: int
    age_ms: int


def rank(model, boards, frame, *, clock=None):
    """Only after the baseline has actually been placed and checked.

    The clock reserve here is incremental. A full unconfirmed layout cannot
    use this shortcut. Never send an input in response to the result.
    """
    def hold(reason):
        return dict(index=0,reason=reason,ranking=[])
    if not isinstance(frame,Frame) or frame.own is not True:
        return hold("stop")
    if frame.unresolved_sale is not False or frame.sale_required is not False:
        return hold("sale")
    if (frame.same is not True or frame.confirmed is not True or frame.conflict is not False
            or frame.device not in ("pc","mumu") or frame.side not in ("bossLeft","bossRight")
            or type(frame.stage) is not str or frame.stage not in STAGES
            or type(frame.scores) is not dict or set(frame.scores)!=set(SCORES)
            or any(not _number(x) or not .95<=x<=1. for x in frame.scores.values())):
        return hold("recheck")
    if (any(type(t) is not int or not 0<t<=215000 for t in (frame.initial_ms,frame.elapsed_ms,frame.hud_ms))
            or type(frame.age_ms) is not int or not 0<=frame.age_ms<1000):
        return hold("clock")
    clock = clock or PrepClock()
    remain = min(frame.initial_ms-frame.elapsed_ms,frame.hud_ms)-frame.age_ms
    floor = round(1000*clock.layout_reserve(0,boss=True))
    need = round(1000*clock.layout_reserve(1,boss=True))
    if not 0<floor<need<remain:
        return hold("deadline")
    state = dict(config=dict(modeId="mode_multi_abyss"),match=dict(stageId=frame.stage,round=15),
                 self=dict(deployField=frame.side))
    blind = set(pc_blind_tiles(state)) if frame.device=="pc" else set()
    confidence = min(frame.scores.values())
    # Proxy penalties, separate from learned outcome probabilities. The
    # conservative safety vetoes above always take precedence over a score.
    cost = .4*(1-confidence)+.05*(need-floor)/(remain-floor)
    if not isinstance(boards,list) or not 1<=len(boards)<=5:
        return hold("invalid")
    ranking, used = [],set()
    try:
        describe(boards[0])
        for i,target in enumerate(boards[1:],1):
            old,new = moved(boards[0],target)
            if old[0] in used:
                return hold("invalid")
            used.add(old[0])
            if _cell(old) in blind or _cell(new) in blind:
                ranking.append(dict(index=i,veto="blind"))
                continue
            pred = predict(model,boards[0],target)
            value = pred["delta"]-cost
            veto = ("support" if pred["support"]<MIN_SUPPORT else "unstable" if pred["votes"]<4 else
                    "cost" if value<=0 else None)
            ranking.append(dict(index=i,veto=veto,utility=value,**pred))
    except (ValueError,TypeError,AttributeError,OverflowError,IndexError,KeyError):
        return hold("invalid")
    win = max((r for r in ranking if not r["veto"]),key=lambda r:r["utility"],default=None)
    return dict(index=win["index"] if win else 0,reason="review" if win else "retain",
                ranking=ranking,cost=cost,remainingMs=remain,requiredMs=need)
