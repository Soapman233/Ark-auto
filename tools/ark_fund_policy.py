"""Offline funding decision. All inputs precede the upgrade and the first sale."""
from math import isfinite
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_fund_point as point
import ark_level_policy as level
from ark_level_policy import FLAGS, GROUPS, HEADS, PrepClock, require, scan_window

VERSION = "ark-fund-1"
FEATURES = (*point.FEATURES,"giftSlots","competing")
SCORES = (*level.SCORES,"inventory","seller","links","gear")
RULE = dict(level.RULE,rewardSlots=2,buy="buy+bonus",sell="sell",maxSales=3)


def features(task,data,cores,gifts):
    q,offer = task["q"],task["offer"]
    require(data[-1]==q["pin"] and point.select(q,data,cores)==offer,"Funding input changed")
    ti,tf,_,_,ids,*_ = data
    other = {t[1] for t,f in zip(ti,tf,strict=True)
             if t[0]==2 and t[1] and t[1]!=q["code"] and f[10]==1 and not f[5]}
    # A new ranking can choose any eligible card after the upgrade.
    competing = sum(ids[j] in other for j in offer["options"])
    return [*offer["x"],gifts[q["code"]],competing]


def state(x):
    require(type(x) is list and len(x)==len(FEATURES) and all(
        type(v) in (int,float) and isfinite(v) and abs(v)<1e6 for v in x),"Invalid input")
    level.state(x[:len(level.FEATURES)])
    s = dict(zip(FEATURES,x,strict=True))
    gap = s["shortfall"]
    require(all(type(s[k]) is int and s[k]>=0 for k in FEATURES[len(level.FEATURES):]
                if k not in ("soldGap","spareRack")) and s["soldGap"]>=0
            and type(s["spareRack"]) is int and s["spareRack"]==5-s["rack"]-s["gear"]
            and gap<=RULE["maxSales"] and gap<=s["safe"] and s["singles"]<=s["safe"]
            and s["soldPairs"]==max(0,gap-s["singles"]) and s["competing"]<=s["safe"]
            and all(s[k]<=1 for k in ("topCore","topLinked","topBoard"))
            and s["giftSlots"]<=2,"Inconsistent funding or inventory")
    return s


def train(rows,held=None):
    require(held is None or held in GROUPS,"Unknown holdout")
    require(len({r["seed"] for r in rows})==len(rows) and all(
        type(r["seed"]) is int and r["cohort"] in GROUPS and state(r["x"]) and
        all(type(r["labels"][k]) is int and r["labels"][k] in (-1,0,1) for k in HEADS)
        for r in rows),"Bad training samples")
    omit = [] if held is None else [held]
    return dict(**FLAGS,version=VERSION,features=list(FEATURES),rule=RULE,held=held,
                full=level.fit(rows,omit),votes={g:level.fit(rows,omit+[g]) for g in GROUPS if g!=held})


def predict(model,x):
    state(x)
    held = model["held"]
    require(model["version"]==VERSION and model["features"]==list(FEATURES) and model["rule"]==RULE
            and (held is None or held in GROUPS) and set(model["votes"])==set(GROUPS)-{held}
            and all(model[k] is v for k,v in FLAGS.items()),"Unrecognized funding model")
    omit = [] if held is None else [held]
    value = level.score(model["full"],x,omit,1)
    votes = [level.score(node,x,omit+[g],1) for g,node in model["votes"].items()]
    return dict(**value,votes=sum(m["delta"]>m["cost"] for m in votes),total=len(votes),
                minSupport=min(m["support"] for m in [value,*votes]))


def scenario(device="pc",left=89900):
    return dict(level.scenario(device,left),scores=dict.fromkeys(SCORES,.99))


def choose(x,value,view):
    """Reserve the whole chain, one recovery scan, formation and Ready, exactly once."""
    s = state(x)
    no = dict(arm="original",feasible=False,deviceInputs=0)
    if (type(view) is not dict or not all(view.get(k) is True for k in
            ("synthetic","canReady","sameFrame","reconciled"))
            or any(view.get(k) is not False for k in ("offers","stopped"))
            or view.get("device") not in ("pc","adb") or type(view.get("left")) is not int
            or not isinstance(view.get("scores"),dict) or set(view["scores"])!=set(SCORES)
            or not all(type(v) in (int,float) and .95<=v<=1 for v in view["scores"].values())):
        return dict(no,reason="review")
    if s["competing"]:
        return dict(no,reason="pair")
    if s["spareRack"]<s["giftSlots"]+RULE["rewardSlots"]:
        return dict(no,reason="rack")
    if s["room"]+s["shortfall"]+s["copies"]-s["fieldCopies"]-1<RULE["rewardSlots"]:
        return dict(no,reason="hand")
    clock = PrepClock()
    boss = s["round"]==14
    floor = clock.layout_reserve(0,boss=boss)
    reserve = (clock._reserve_for(RULE["buy"],boss)+clock._reserve_for("level",boss)-floor
               +s["shortfall"]*(clock._reserve_for(RULE["sell"],boss)-floor))
    scan = scan_window(False,s["round"],view["device"]=="pc","mode_multi_abyss",())
    need = round(1000*(clock.end_window(reserve,s["cap"],boss=boss)["nextSec"]+scan["scanSec"]))
    if view["left"]<=need:
        return dict(no,reason="late",needMs=need)
    penalty = RULE["time"]*need/view["left"]+RULE["uncertainty"]*(1-min(view["scores"].values()))
    pick = (value["minSupport"]>=RULE["minSupport"] and value["total"]>=4 and
            value["votes"]>=value["total"]*RULE["majority"] and value["delta"]>value["cost"]+penalty)
    return dict(arm="fund" if pick else "original",feasible=True,reason="compare",
                deviceInputs=0,needMs=need,penalty=penalty)
