"""Learn which own R15 plans are at risk. Offline triage only, never an input order.

Inputs are the proposed original formation before combat. Do not supply the
number of alternatives, preview results, real teammate, outcome or match ID.
"""
from dataclasses import dataclass
from math import exp, fsum, isfinite, sqrt

from ark_own_board import features_undirected, NAMES_UNDIRECTED


VERSION = "ark-own-risk-1"
PENALTY = 20.
CLIP = 4.
FRACTION = .2


def _number(x):
    return type(x) in (int, float) and -1e8 < x < 1e8 and isfinite(x)


def _sigmoid(z):
    return 1/(1 + exp(-max(-50., min(50., z))))


def _transform(x, means, scales):
    return [max(-CLIP, min(CLIP, (v-mu)*s)) for v,mu,s in zip(x,means,scales,strict=True)]


def fit(examples):
    """L2 logistic regression with one unweighted observation per opening.

    The intercept is unpenalized. A zero-variance input contributes zero even
    when an unseen test formation has a different value in that column.
    """
    import numpy as np
    examples = list(examples)
    if not examples or any(type(missed) is not bool for _,missed in examples):
        raise ValueError("Expected original formation and binary hidden loss")
    x = [features_undirected(board) for board,_ in examples]
    y = np.array([float(missed) for _,missed in examples])
    if not 0 < sum(y) < len(y):
        raise ValueError("Both outcomes are required")
    means, scales = [], []
    for col in zip(*x, strict=True):
        mu = fsum(col)/len(col)
        sd = sqrt(fsum((v-mu)**2 for v in col)/len(col))
        means.append(mu)
        scales.append(0. if sd < 1e-9 else 1./sd)
    design = np.array([[1., *_transform(a,means,scales)] for a in x])
    regularizer = np.diag([0.] + [PENALTY]*len(means))
    w = np.zeros(design.shape[1])
    for _ in range(60):
        p = np.array([_sigmoid(z) for z in design @ w])
        hessian = (design.T*(p*(1-p))) @ design + regularizer
        delta = np.linalg.solve(hessian, design.T @ (p-y) + regularizer @ w)
        w -= delta
        if float(np.max(abs(delta))) < 1e-10:
            break
    else:
        raise ArithmeticError("Risk fit did not converge")
    model = dict(version=VERSION, inputs=list(NAMES_UNDIRECTED), means=means, scales=scales,
                 weights=w.tolist(), n=len(y), misses=int(sum(y)), penalty=PENALTY,
                 offline=True, deployed=False, deviceInputs=0)
    # Set the threshold once from the training distribution. Report realized
    # load separately. Ties at the cutoff never authorize extra work.
    ranked = sorted((score(model,board) for board,_ in examples),reverse=True)
    model["threshold"] = ranked[int(len(ranked)*FRACTION)]
    return model


def score(model, board):
    width = len(NAMES_UNDIRECTED)
    if (not isinstance(model,dict) or model.get("version")!=VERSION
            or model.get("inputs")!=list(NAMES_UNDIRECTED)
            or model.get("offline") is not True or model.get("deployed") is not False
            or type(model.get("deviceInputs")) is not int or model["deviceInputs"] != 0
            or model.get("penalty")!=PENALTY
            or any(type(model.get(k)) is not int for k in ("n","misses"))
            or not 0 < model["misses"] < model["n"]
            or any(not isinstance(model.get(k),list) or len(model[k])!=width+extra
                   or not all(map(_number,model[k])) for k,extra in (("weights",1),("means",0),("scales",0)))
            or any(s<0 for s in model["scales"])):
        raise ValueError("Unsupported risk model")
    x = _transform(features_undirected(board),model["means"],model["scales"])
    return _sigmoid(fsum(a*b for a,b in zip([1., *x],model["weights"],strict=True)))


@dataclass(frozen=True)
class Window:
    own: bool
    current: bool
    conflict: bool
    pending_sale: bool
    needs_sale: bool
    confidence: float
    remaining_ms: int
    age_ms: int
    reserve_ms: int
    execute_ms: int
    preview_ms: int
    peers_complete: bool


def schedule(model, board, window):
    """Review a possible computation. Nothing here permits a move or sale.

    Time starts at the observation. Reserve includes Ready, execute includes
    the full path to the final layout, re-reading, receipts and cleanup.
    """
    if (not isinstance(window,Window) or window.own is not True
            or window.current is not True or window.conflict is not False):
        return "recheck"
    if window.pending_sale is not False or window.needs_sale is not False:
        return "hold"
    if not _number(window.confidence) or not .95<=window.confidence<=1:
        return "recheck"
    if (any(type(t) is not int or not 0<t<=215000 for t in (
            window.remaining_ms,window.reserve_ms,window.execute_ms,window.preview_ms))
            or type(window.age_ms) is not int or not 0<=window.age_ms<1000
            or window.reserve_ms<26000 or window.preview_ms>3000):
        return "recheck"
    if window.remaining_ms-window.age_ms <= window.reserve_ms+window.execute_ms+window.preview_ms:
        return "hold"
    try:
        value = score(model,board)
    except ValueError:
        return "recheck"
    threshold = model.get("threshold")
    if not _number(threshold) or not 0<threshold<1:
        return "recheck"
    if value<=threshold:
        return "hold"
    return "preview" if window.peers_complete is True else "missing-peers"
