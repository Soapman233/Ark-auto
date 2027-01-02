"""Training-only paired sale ranking. Never submits, retries or authorizes a sale."""
from math import fsum, isfinite
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_move_policy as learner
from ark_sale_point import FEATURES, require
from desktop_clock import PrepClock
from desktop_joint import scan_window

ARMS = ("other", "end")
TEAMS = learner.GROUPS
AUX = ("main", "entry", "extraLast", "resold", "retained")
RULE = dict(ridge=32., votes=.75, minSupport=3, main=.25, entry=.10, last=.10, repeat=.02)
FLAGS = dict(offline=True, trainingOnly=True, deployed=False, deviceInputs=0,
             independent=False, verifiedLive=False)
SCORES = ("round","timer","ready","funds","target","alternative","price","roster")
VERSION = "ark-sale-1"


def vector(x):
    require(type(x) is list and len(x) == len(FEATURES)
            and all(type(v) in (float,int) and isfinite(v) and abs(v)<1e6 for v in x),
            "Invalid observation")
    return x


def subset(rows, exclude=()):
    seen, teams, selected = set(), set(), []
    require(set(exclude) <= set(TEAMS) and len(set(exclude)) <= 2, "Unrecognized holdout")
    for r in rows:
        s,g = r["seed"],r["cohort"]
        require(type(s) is int and s not in seen and g in TEAMS, "Unbound training opening")
        seen.add(s)
        if g not in exclude:
            teams.add(g)
            selected.append((g,vector(r["x"]),r["effects"]))
    require(teams == set(TEAMS)-set(exclude), "Missing team")
    return selected


def fit(rows, exclude=()):
    import numpy as np
    selected = subset(rows, exclude)
    # Each intervention has its own paired win/loss/tie head. The other
    # outcomes are never used to normalize observations or select a cohort.
    X = np.asarray([x for _,x,_ in selected],dtype=float)
    mu, sd = X.mean(0), X.std(0)
    scale = np.divide(1.,sd,out=np.zeros_like(sd),where=sd>1e-8)
    Z = np.column_stack([np.ones(len(X)),np.clip((X-mu)*scale,-3.,3.)])
    penalty = np.diag([0.]+[RULE["ridge"]]*len(FEATURES))
    arms = {}
    for arm in ARMS:
        labels = [v[arm] for _,_,v in selected]
        require(all(type(t[k]) is int and (t[k] in (-1,0,1) if k in ("hidden","entry","main")
                else t[k] in (0,1)) for t in labels for k in ("hidden",*AUX)), "Invalid effects")
        y = np.asarray([[t[k] for k in AUX] for t in labels],dtype=float)
        weights = np.linalg.solve(Z.T@Z+penalty,Z.T@y)
        games = [(g,[(x,v[arm]["hidden"])]) for g,x,v in selected]
        counts = [sum(t["hidden"] == k for t in labels) for k in (1,-1)]
        arms[arm] = dict(net=learner._fit(games) if min(counts) else None,
                         gains=counts[0], losses=counts[1], aux=weights.T.tolist())
    return dict(exclude=sorted(exclude), games=len(X), means=mu.tolist(), scale=scale.tolist(), arms=arms)


def train(rows, held=None):
    require(held is None or held in TEAMS, "Unknown team")
    drop = [] if held is None else [held]
    return dict(**FLAGS, version=VERSION, features=list(FEATURES), rule=RULE.copy(), held=held,
                full=fit(rows,drop), votes={g:fit(rows,[*drop,g]) for g in TEAMS if g != held})


def evaluate(node, x, arm, exclude):
    require(node["exclude"] == sorted(exclude), "Held-out team leaked")
    m = node["arms"][arm]
    support = min(m["gains"],m["losses"])
    if not support:
        return None
    net = m["net"]
    require(net["games"] == node["games"] and all(net[k] == m[k] for k in ("gains","losses")),
            "Inconsistent training support")
    up,down = learner.probabilities(net,x)
    z = [1.]+[min(3.,max(-3.,(v-u)*s)) for v,u,s in zip(x,node["means"],node["scale"],strict=True)]
    pred = {}
    for key,w in zip(AUX,m["aux"],strict=True):
        y = fsum(a*b for a,b in zip(z,w,strict=True))
        require(isfinite(y), "Invalid risk")
        pred[key] = min(1.,max(-1. if key in ("main","entry") else 0.,y))
    cost = (RULE["main"]*max(0.,-pred["main"]) + RULE["entry"]*max(0.,-pred["entry"])
            + RULE["last"]*pred["extraLast"] + RULE["repeat"]*pred["resold"])
    return dict(gain=up,loss=down,delta=up-down,penalty=cost,support=support,**pred)


def predict(model,x):
    vector(x)
    held = model["held"]
    require(model["version"] == VERSION and model["features"] == list(FEATURES)
            and model["rule"] == RULE and (held is None or held in TEAMS)
            and all(model[k] is v for k,v in FLAGS.items()) and set(model["votes"]) == set(TEAMS)-{held},
            "Unbound sale model")
    drop = [] if held is None else [held]
    scores = {}
    for arm in ARMS:
        full = evaluate(model["full"],x,arm,drop)
        votes = [evaluate(m,x,arm,[*drop,g]) for g,m in model["votes"].items()]
        if full:
            scores[arm] = dict(full, votes=sum(bool(v and v["delta"] > v["penalty"]) for v in votes),
                               total=len(votes), minSupport=min((v or {}).get("support",0) for v in [full,*votes]))
    return scores


def scenario(*, award, device="pc", left=89900):
    return dict(synthetic=True, device=device, remainingMs=left, scores=dict.fromkeys(SCORES,.99),
                same=True, canReady=True, stopped=False, unresolvedSale=False, uncertainUid=False,
                rewardSale=award)


def choice(scores, x, view):
    """Offline pressure test. A veto leaves the simulator unchanged and requests review."""
    state = dict(zip(FEATURES,vector(x),strict=True))
    abstain = dict(arm="original",reason="review",deviceInputs=0)
    if (not isinstance(view,dict) or view.get("synthetic") is not True or view.get("device") not in ("pc","adb")
            or any(view.get(k) is not False for k in ("stopped","unresolvedSale","uncertainUid"))
            or view.get("same") is not True or view.get("canReady") is not True or state["deployed"] < 1
            or not isinstance(view.get("scores"),dict) or set(view["scores"]) != set(SCORES)
            or not all(type(v) in (float,int) and .95 <= v <= 1 for v in view["scores"].values())
            or type(view.get("rewardSale")) is not bool
            or type(view.get("remainingMs")) is not int or view["remainingMs"] <= 0):
        return abstain
    pc = view["device"] == "pc"
    rnd, cap = state["round"], state["cap"]
    clock, boss = PrepClock(), rnd == 14
    if type(rnd) is not int or not 1 <= rnd <= 14 or type(cap) is not int or not 1 <= cap <= 12:
        return abstain
    # Charge one complete scan and layout through Ready. The alternate
    # sale also budgets a new purchase and restoration of a vacated cell.
    ready = clock.layout_reserve(0,boss=boss)
    scan = max(30,scan_window(True,rnd,pc,"mode_multi_abyss",())["baseSec"])
    layout = clock.end_window(ready,cap,boss=boss)["endSec"]
    sale = (7.6 if state["board"] else 12.9) if pc else 6.2
    if view["rewardSale"]:
        sale = max(sale,clock._reserve_for("sell+award",boss)-ready)
    buy = clock._reserve_for("buy+bonus" if state["fundMerge"] or state["affordMerge"] else "buy",boss)-ready
    duration = sale + buy + ((4.2 if pc else 3.5)+1 if state["board"] else 0.)
    need = dict(end=round(1000*(scan+layout)), other=round(1000*(scan+layout+duration)))
    left = view["remainingMs"]
    risk = .4*(1-min(view["scores"].values()))
    pick, best = "original", 0.
    for arm in ARMS:
        p = scores.get(arm)
        if (not p or p["minSupport"] < RULE["minSupport"] or p["votes"] < p["total"]*RULE["votes"]
                or left <= need[arm]):
            continue
        cost = risk + .05*(need[arm]-ready*1000)/(left-ready*1000)
        value = p["delta"]-p["penalty"]-cost
        if value > best:
            pick,best = arm,value
    return dict(arm=pick,reason="compare" if pick != "original" else "review",
                needMs=need, margin=best,deviceInputs=0)
