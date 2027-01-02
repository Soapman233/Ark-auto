"""Offline conditional value of merging after a verified sale. No device commands."""
from math import isfinite
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_merge_point import FEATURES, require
from ark_move_policy import GROUPS, _fit, probabilities
from desktop_clock import PrepClock
from desktop_joint import scan_window

FLAGS = dict(trainingOnly=True,offline=True,deployed=False,deviceInputs=0,verifiedLive=False,independent=False)
VERSION = "ark-after-sale-1"
RULE = dict(minSupport=3,majority=.75,main=.25,entry=.10,extraCore=.1,uncertainty=.4,time=.05)
HEADS = ("hidden","main","entry","core")
SCORES = ("round","ready","funds","slot","price","ingredients","roster","clock")


def state(x):
    require(type(x) is list and len(x)==len(FEATURES)
            and all(type(n) in (int,float) and isfinite(n) and abs(n)<1e6 for n in x),"Invalid features")
    s = dict(zip(FEATURES,x,strict=True))
    require(all(type(s[k]) is int for k in FEATURES[:-1]) and 1<=s["round"]<=14 and s["life"]>0
            and 1<=s["field"]<=s["cap"]<=12 and 0<s["mergeCost"]<=s["gold"] and s["salePrice"]>0
            and 0<=s["onBoard"]<=s["copies"] and 1<=s["copies"]<=2 and 1<=s["room"]<=10
            and s["gap"]>=0,"Impossible merge")
    return s


def effects(row):
    a,b = row["original"],row["merge"]
    return dict(hidden=int(b["hcl"])-int(a["hcl"]),main=int(b["win"])-int(a["win"]),
                entry=int(b["hid"])-int(a["hid"]),core=int(b["last"]<a["last"])-int(b["last"]>a["last"]))


def fit(rows,drop):
    games = [row for row in rows if row["cohort"] not in drop]
    require(set(drop)<=set(GROUPS) and len(set(drop))<=2 and
            {g["cohort"] for g in games}==set(GROUPS)-set(drop),"Unexpected team")
    heads = {}
    for h in HEADS:
        targets = [(r["cohort"],[(r["x"],r["labels"][h])]) for r in games]
        wins = sum(r["labels"][h]==1 for r in games)
        lost = sum(r["labels"][h]==-1 for r in games)
        heads[h] = dict(gains=wins,losses=lost,net=_fit(targets) if wins and lost else None)
    return dict(exclude=sorted(drop),count=len(games),heads=heads)


def train(rows,held=None):
    require(held is None or held in GROUPS,"Wrong holdout")
    require(len({r["seed"] for r in rows})==len(rows) and all(
        r["cohort"] in GROUPS and type(r["seed"]) is int and state(r["x"]) and
        all(type(r["labels"][k]) is int and r["labels"][k] in (-1,0,1) for k in HEADS)
        for r in rows),"Bad training samples")
    omit = [] if held is None else [held]
    return dict(**FLAGS,version=VERSION,features=list(FEATURES),rule=RULE.copy(),held=held,
                full=fit(rows,omit),votes={g:fit(rows,omit+[g]) for g in GROUPS if g!=held})


def score(node,x,omit):
    require(node["exclude"]==sorted(omit),"Unseen team in fit")
    heads = {}
    for h,info in node["heads"].items():
        net = info["net"]
        if net is None:
            # Without a two-sided fit use the training frequency for auxiliary
            # costs only. A one-sided win head cannot approve a merge.
            up,down = (info[k]/node["count"] for k in ("gains","losses"))
        else:
            require(net["games"]==node["count"] and all(net[k]==info[k] for k in ("gains","losses")),
                    "Unbound model")
            up,down = probabilities(net,x)
        heads[h] = dict(up=up,down=down)
    hidden = node["heads"]["hidden"]
    delta = heads["hidden"]["up"]-heads["hidden"]["down"]
    cost = sum(RULE[key]*heads[h]["down"] for key,h in
               (("main","main"),("entry","entry"),("extraCore","core")))
    return dict(heads=heads,delta=delta,cost=cost,support=min(hidden["gains"],hidden["losses"]))


def predict(model,x):
    state(x)
    held = model["held"]
    require(model["version"]==VERSION and model["features"]==list(FEATURES) and model["rule"]==RULE
            and (held is None or held in GROUPS) and set(model["votes"])==set(GROUPS)-{held}
            and all(model[k] is v for k,v in FLAGS.items()),"Unrecognized fit")
    omit = [] if held is None else [held]
    value = score(model["full"],x,omit)
    votes = [score(node,x,omit+[team]) for team,node in model["votes"].items()]
    return dict(**value,votes=sum(m["delta"]>m["cost"] for m in votes),total=len(votes),
                minSupport=min(m["support"] for m in [value,*votes]))


def rack_risk(tokens,code,copies):
    """Conservative training-only veto. Do not assume returned items will fit."""
    sources = [t for t in tokens if t[:2]==(1,code)]
    require(len(sources)==copies>0,"Missing equipped operator")
    returns = sum(bool(item) for t in sources for item in t[2:5])
    loose = sum(t[0]==4 and t[11]==3 for t in tokens)
    return loose+returns>5


def scenario(device="pc",left=89900):
    return dict(synthetic=True,device=device,left=left,stopped=False,canReady=True,sameFrame=True,
                saleConfirmed=True,reconciled=True,offers=False,rackRisk=False,scores=dict.fromkeys(SCORES,.99))


def choose(x,value,view):
    """Synthetic pressure test. Any uncertainty leaves the paired simulator on control."""
    s = state(x)
    review = dict(arm="original",reason="review",feasible=False,deviceInputs=0)
    if (type(view) is not dict or not all(view.get(k) is True for k in
            ("synthetic","canReady","sameFrame","saleConfirmed","reconciled"))
            or any(view.get(k) is not False for k in ("offers","stopped","rackRisk"))
            or view.get("device") not in ("pc","adb") or type(view.get("left")) is not int
            or not isinstance(view.get("scores"),dict) or set(view["scores"])!=set(SCORES)
            or not all(type(v) in (int,float) and .95<=v<=1 for v in view["scores"].values())):
        return review
    clock = PrepClock()
    boss = s["round"]==14
    reserve = clock._reserve_for("buy+bonus",boss)
    scan = scan_window(False,s["round"],view["device"]=="pc","mode_multi_abyss",())
    budget = clock.end_window(reserve,s["cap"],boss=boss)["nextSec"]+scan["scanSec"]
    need = round(1000*budget)
    if view["left"]<=need:
        return dict(review,reason="late",needMs=need)
    penalty = RULE["time"]*need/view["left"]+RULE["uncertainty"]*(1-min(view["scores"].values()))
    pick = (value["minSupport"]>=RULE["minSupport"] and value["total"]>=4 and
            value["votes"]>=value["total"]*RULE["majority"] and value["delta"]>value["cost"]+penalty)
    return dict(arm="merge" if pick else "original",feasible=True,reason="compare",deviceInputs=0,
                needMs=need,penalty=penalty)
