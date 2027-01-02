"""Single offline recommendation at the first unaffordable upgrade + merge pair."""
from math import isfinite
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_level_point import FEATURES, require
from ark_move_policy import GROUPS, _fit, probabilities
from desktop_clock import PrepClock
from desktop_joint import scan_window

FLAGS = dict(trainingOnly=True,offline=True,deployed=False,deviceInputs=0,verifiedLive=False,independent=False)
VERSION = "ark-level-order-1"
COSTS = dict(main=.25,entry=.10,core=.1,resale=.05)
HEADS = ("hidden",*COSTS)
RULE = dict(minSupport=3,majority=.75,costs=COSTS,uncertainty=.4,time=.05)
SCORES = ("round","level","funds","price","upgrade","ingredients","roster","clock")


def state(x):
    require(type(x) is list and len(x)==len(FEATURES)
            and all(type(n) in (int,float) and isfinite(n) and abs(n)<1e6 for n in x),"Invalid features")
    s = dict(zip(FEATURES,x,strict=True))
    require(all(type(s[k]) is int and s[k]>=0 for k in FEATURES[:-1]) and 1<=s["round"]<=14
            and s["life"]>0 and 1<=s["deployed"]<=s["cap"]<=12 and 1<=s["room"]<=10
            and 0<s["price"]<=s["cash"] and 0<s["upgradePrice"]<=s["cash"]
            and s["upgradePrice"]+s["price"]-s["cash"]==s["shortfall"]>0
            and 0<=s["fieldCopies"]<=s["copies"] and 1<=s["copies"]<=2,"Impossible budget or board")
    return s


def effects(row):
    """Positive outcomes always favor upgrading first, regardless of the original action."""
    a,b = row["level"],row["merge"]
    return dict(hidden=int(a["hcl"])-int(b["hcl"]),main=int(a["win"])-int(b["win"]),
                entry=int(a["hid"])-int(b["hid"]),core=int(a["last"]<b["last"])-int(a["last"]>b["last"]),
                resale=int(b["resold"])-int(a["resold"]))


def fit(rows,omit):
    games = [r for r in rows if r["cohort"] not in omit]
    require({r["cohort"] for r in games}==set(GROUPS)-set(omit),"Missing cohort")
    heads = {}
    for h in HEADS:
        targets = [(r["cohort"],[(r["x"],r["labels"][h])]) for r in games]
        gains = sum(r["labels"][h]==1 for r in games)
        losses = sum(r["labels"][h]==-1 for r in games)
        heads[h] = dict(gains=gains,losses=losses,net=_fit(targets) if gains and losses else None)
    return dict(exclude=sorted(omit),count=len(games),heads=heads)


def train(rows,held=None):
    require(held is None or held in GROUPS,"Unknown holdout")
    require(len({r["seed"] for r in rows})==len(rows) and all(
        r["cohort"] in GROUPS and type(r["seed"]) is int and state(r["x"]) and
        all(type(r["labels"][k]) is int and r["labels"][k] in (-1,0,1) for k in HEADS)
        for r in rows),"Bad training samples")
    omit = [] if held is None else [held]
    return dict(**FLAGS,version=VERSION,features=list(FEATURES),rule=dict(RULE,costs=dict(COSTS)),held=held,
                full=fit(rows,omit),votes={g:fit(rows,omit+[g]) for g in GROUPS if g!=held})


def score(node,x,omit,direction):
    require(node["exclude"]==sorted(omit) and set(node["heads"])==set(HEADS),"Unbound holdout")
    heads = {}
    for h,info in node["heads"].items():
        net = info["net"]
        if net is None:
            up,down = (info[k]/node["count"] for k in ("gains","losses"))
        else:
            require(net["games"]==node["count"] and all(net[k]==info[k] for k in ("gains","losses")),
                    "Unbound model")
            up,down = probabilities(net,x)
        if direction<0:
            up,down = down,up
        heads[h] = dict(up=up,down=down)
    hidden = node["heads"]["hidden"]
    delta = heads["hidden"]["up"]-heads["hidden"]["down"]
    cost = sum(weight*heads[h]["down"] for h,weight in COSTS.items())
    return dict(heads=heads,delta=delta,cost=cost,support=min(hidden["gains"],hidden["losses"]))


def predict(model,x,base):
    s = state(x)
    held = model["held"]
    require(base in ("level","merge") and (s["advantage"]==0 or (base=="level")==(s["advantage"]>0))
            and model["version"]==VERSION and model["features"]==list(FEATURES) and model["rule"]==RULE
            and (held is None or held in GROUPS) and set(model["votes"])==set(GROUPS)-{held}
            and all(model[k] is v for k,v in FLAGS.items()),"Unrecognized fit or original choice")
    omit = [] if held is None else [held]
    direction = 1 if base=="merge" else -1
    value = score(model["full"],x,omit,direction)
    votes = [score(node,x,omit+[team],direction) for team,node in model["votes"].items()]
    return dict(**value,base=base,other="level" if direction>0 else "merge",
                votes=sum(m["delta"]>m["cost"] for m in votes),total=len(votes),
                minSupport=min(m["support"] for m in [value,*votes]))


def scenario(device="pc",left=89900):
    return dict(synthetic=True,device=device,left=left,stopped=False,canReady=True,sameFrame=True,
                reconciled=True,offers=False,scores=dict.fromkeys(SCORES,.99))


def choose(x,value,view):
    """Budget a complete further read before Ready. Abstention keeps the simulation unchanged."""
    s = state(x)
    review = dict(arm=value["base"],reason="review",feasible=False,deviceInputs=0)
    if (type(view) is not dict or not all(view.get(k) is True for k in
            ("synthetic","canReady","sameFrame","reconciled"))
            or any(view.get(k) is not False for k in ("offers","stopped"))
            or view.get("device") not in ("pc","adb") or type(view.get("left")) is not int
            or not isinstance(view.get("scores"),dict) or set(view["scores"])!=set(SCORES)
            or not all(type(v) in (int,float) and .95<=v<=1 for v in view["scores"].values())
            or s["gear"]+s["rack"]>5):
        return review
    clock = PrepClock()
    boss = s["round"]==14
    reserve = clock._reserve_for("level" if value["other"]=="level" else "buy+bonus",boss)
    scan = scan_window(False,s["round"],view["device"]=="pc","mode_multi_abyss",())
    need = round(1000*(clock.end_window(reserve,s["cap"],boss=boss)["nextSec"]+scan["scanSec"]))
    if view["left"]<=need:
        return dict(review,reason="late",needMs=need)
    penalty = RULE["time"]*need/view["left"]+RULE["uncertainty"]*(1-min(view["scores"].values()))
    pick = (value["minSupport"]>=RULE["minSupport"] and value["total"]>=4 and
            value["votes"]>=value["total"]*RULE["majority"] and value["delta"]>value["cost"]+penalty)
    return dict(arm=value["other"] if pick else value["base"],feasible=True,reason="compare",
                deviceInputs=0,needMs=need,penalty=penalty)
