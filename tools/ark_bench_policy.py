"""Offline paired withdrawal estimates. No interaction with a controller or a device."""
from math import exp, fsum, isfinite
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_bench_point import FEATURES, require
from ark_level_policy import FLAGS, GROUPS, PrepClock, scan_window, scenario as base_view

VERSION = "ark-bench-1"
HEADS = ("rapid","fielded","gain","loss","mainLoss","entryLoss")
SCORES = ("round","clock","funds","price","core","roster","hand","links","gear","identity")
RULE = dict(l2=8.,clip=3.,minSupport=3,rapid=.5,fielded=.1,time=.05,uncertainty=.4,
            rapidCost=.05,mainCost=.25,entryCost=.10)


def state(x):
    require(type(x) is list and len(x)==len(FEATURES)
            and all(type(v) in (int,float) and isfinite(v) and 0<=v<1e6 for v in x)
            and all(type(v) is int for v in x[:-2]),"Bad withdrawal features")
    s = dict(zip(FEATURES,x,strict=True))
    require(7<=s["round"]<=14 and s["life"]>0 and 1<=s["level"]<=6
            and 1<=s["field"]<=s["cap"]<=12 and 0<s["room"]<=10-s["hand"]
            and max(s["handElite"],s["handCore"],s["handGear"])<=s["hand"]
            and s["handTier"]<=6 and s["gear"]<=3 and 1<=s["familyCount"]<=4
            and max(s["linked"],s["elite"],s["front"])<=1 and s["price"]>0,"Impossible inventory")
    return s


def labels(row):
    old,new = row["original"],row["bench"]
    delay = new["delayToSale"]
    require(delay is None or (type(delay) is int and delay>0),"Invalid resale delay")
    return dict(rapid=delay is not None and delay<=2,fielded=new["current"]["onBoard"],
                gain=new["hcl"] and not old["hcl"],loss=old["hcl"] and not new["hcl"],
                mainLoss=old["win"] and not new["win"],entryLoss=old["hid"] and not new["hid"])


def _fit(x,y):
    """Ridge logistic regression with an unpenalized intercept and no invented positives."""
    import numpy as np
    n = int(y.sum())
    if n in (0,len(y)):
        return dict(count=n,weights=None)
    w = np.zeros(x.shape[1])
    w[0] = np.log(n/(len(y)-n))
    penalty = np.eye(len(w))*RULE["l2"]
    penalty[0,0] = 0
    for _ in range(40):
        p = 1/(1+np.exp(-np.clip(x@w,-40,40)))
        gradient = x.T@(p-y)+penalty@w
        hessian = (x.T*(p*(1-p)))@x+penalty
        step = np.linalg.solve(hessian,gradient)
        w -= step
        if max(abs(step))<1e-9:
            return dict(count=n,weights=w.round(11).tolist())
    raise ValueError("Unconverged withdrawal fit")


def train(rows,held=None):
    require(held is None or held in GROUPS,"Bad holdout")
    games = [r for r in rows if r["cohort"]!=held]
    require({r["cohort"] for r in games}==set(GROUPS)-{held}
            and len({r["seed"] for r in rows})==len(rows)
            and all(state(r["x"]) and set(r["y"])==set(HEADS)
                    and all(type(t) is bool for t in r["y"].values()) for r in games),"Bad training cases")
    import numpy as np
    x = np.array([r["x"] for r in games],dtype=float)
    mean = x.mean(axis=0).round(11)
    scale = x.std(axis=0).round(11)
    scale[scale==0] = 1
    z = np.column_stack((np.ones(len(x)),np.clip((x-mean)/scale,-RULE["clip"],RULE["clip"])))
    heads = {k:_fit(z,np.array([r["y"][k] for r in games],dtype=float)) for k in HEADS}
    return dict(**FLAGS,version=VERSION,features=list(FEATURES),rule=dict(RULE),held=held,
                n=len(games),mean=mean.tolist(),scale=scale.tolist(),heads=heads)


def predict(net,x,held=None):
    state(x)
    require(net["version"]==VERSION and net["held"]==held and net["features"]==list(FEATURES)
            and net["rule"]==RULE and all(net[k] is v for k,v in FLAGS.items()) and net["n"]>0
            and set(net["heads"])==set(HEADS) and all(isfinite(v) and v>0 for v in net["scale"])
            and all(isfinite(v) for v in net["mean"]),"Unbound fit")
    cap = RULE["clip"]
    z = [1]+[max(-cap,min(cap,(v-m)/s)) for v,m,s in zip(x,net["mean"],net["scale"],strict=True)]
    prob,base = {},{}
    for key,node in net["heads"].items():
        n,w = node["count"],node["weights"]
        require(type(n) is int and 0<=n<=net["n"] and (w is None)==(n in (0,net["n"])),"Unbound head")
        base[key] = n/net["n"]
        if w is None:
            prob[key] = base[key]
        else:
            require(all(isfinite(t) for t in w),"Invalid model")
            a = fsum(t*v for t,v in zip(w,z,strict=True))
            prob[key] = round(1/(1+exp(-max(-40,min(40,a)))),10)
    return dict(prob=prob,base=base,support=min(net["heads"][k]["count"] for k in ("gain","loss")))


def scenario(device="pc",left=89900):
    return dict(base_view(device,left),sameUid=True,lastCopy=True,slot=True,
                overflow=False,scores=dict.fromkeys(SCORES,.99))


def choose(x,prediction,view):
    """Only a comparison in simulation. No advice can approve a physical sale."""
    s = state(x)
    skip = dict(change=False,feasible=False,deviceInputs=0)
    if (type(view) is not dict or not all(view.get(k) is True for k in
            ("synthetic","canReady","sameFrame","reconciled","sameUid","lastCopy","slot"))
            or any(view.get(k) is not False for k in ("offers","stopped","overflow"))
            or view.get("device") not in ("pc","adb") or type(view.get("left")) is not int
            or not isinstance(view.get("scores"),dict) or set(view["scores"])!=set(SCORES)
            or not all(type(v) in (int,float) and .95<=v<=1 for v in view["scores"].values())):
        return dict(skip,reason="review")
    clock = PrepClock()
    boss = s["round"]==14
    reserve = 2*clock._reserve_for("move",boss)-clock.layout_reserve(0,boss=boss)
    scan = scan_window(False,s["round"],view["device"]=="pc","mode_multi_abyss",())
    need = round(1000*(clock.end_window(reserve,s["cap"],boss=boss)["nextSec"]+scan["scanSec"]))
    if view["left"]<=need:
        return dict(skip,reason="late",needMs=need)
    p = prediction["prob"]
    require(set(p)==set(HEADS) and all(type(v) in (float,int) and 0<=v<=1 for v in p.values()),
            "Invalid forecast")
    cost = (RULE["time"]*need/view["left"]+RULE["uncertainty"]*(1-min(view["scores"].values()))
            +RULE["mainCost"]*p["mainLoss"]+RULE["entryCost"]*p["entryLoss"]+RULE["rapidCost"]*p["rapid"])
    enough = prediction["support"]>=RULE["minSupport"]
    change = enough and p["gain"]-p["loss"]>cost and p["rapid"]<RULE["rapid"]
    return dict(change=change,feasible=True,reason="compare" if enough else "support",
                needMs=need,cost=cost,deviceInputs=0)
