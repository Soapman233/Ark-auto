"""Two offline comparisons. Later observations cannot influence the first sale."""
from math import isfinite
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import ark_reoffer_point as point
import ark_level_policy as level
from ark_level_policy import FLAGS, GROUPS, HEADS, PrepClock, require, scan_window

VERSION = "ark-reoffer-1"
STAGES = ("swap","end")
FIELDS = {"swap":point.FEATURES,"end":point.FEATURES+point.LATER}
SCORES = ("round","clock","funds","core","seller","links","gear","inventory","offers","identity")
RULE = dict(level.RULE,pairRisk=.05,tierRisk=.02,onlySameCard=True)


def state(stage,x):
    require(stage in STAGES and type(x) is list and len(x)==len(FIELDS[stage])
            and all(type(v) in (int,float) and isfinite(v) and 0<=v<1e6 for v in x),"Bad features")
    s = dict(zip(FIELDS[stage],x,strict=True))
    require(all(type(v) is int for k,v in s.items() if not k.endswith("Gap"))
            and 1<=s["round"]<=14 and s["life"]>0 and 1<=s["level"]<=6 and s["room"]<=10
            and s["board"]<=1 and s["linked"]<=1 and s["gear"]<=3 and s["canUpgrade"]<=1
            and 1<=s["deployed"]<=s["cap"]<=12 and 1<=s["coreFamilies"]<=4
            and 1<=s["coreTier"]<=6 and 1<=s["otherTier"]<=6
            and 0<=s["singles"]<=s["alternatives"]<=10 and s["alternatives"]>0
            and s["otherCopies"]==(1 if s["singles"] else 2),"Invalid hand or roster")
    if stage=="end":
        require(0<s["delay"]<160 and s["newRoom"]<=10 and s["newDeployed"]<=12
                and s["newGear"]<=3 and s["newBoard"]<=1,"Bad later observation")
    return s


def effects(before,after):
    """All labels favor the new choice. A reacquired family member is not the original UID."""
    return dict(hidden=int(after["hcl"])-int(before["hcl"]),main=int(after["win"])-int(before["win"]),
                entry=int(after["hid"])-int(before["hid"]),
                core=int(after["cores14"]>before["cores14"])-int(after["cores14"]<before["cores14"]),
                resale=int(after["current"]["uid"])-int(before["current"]["uid"]))


def train(rows,stage,held=None):
    require(stage in STAGES and (held is None or held in GROUPS) and len(rows)==len({r["seed"] for r in rows})
            and all(type(r["seed"]) is int and r["cohort"] in GROUPS and state(stage,r["x"])
                    and set(r["labels"])==set(HEADS) and all(type(v) is int and v in (-1,0,1)
                    for v in r["labels"].values()) for r in rows),"Bad training rows")
    omit = [] if held is None else [held]
    return dict(**FLAGS,version=VERSION,stage=stage,features=list(FIELDS[stage]),rule=RULE,held=held,
                full=level.fit(rows,omit),votes={g:level.fit(rows,omit+[g]) for g in GROUPS if g!=held})


def predict(net,stage,x):
    state(stage,x)
    held = net["held"]
    require(net["version"]==VERSION and net["stage"]==stage and net["features"]==list(FIELDS[stage])
            and net["rule"]==RULE and (held is None or held in GROUPS)
            and set(net["votes"])==set(GROUPS)-{held} and all(net[k] is v for k,v in FLAGS.items()),
            "Unbound model")
    omit = [] if held is None else [held]
    value = level.score(net["full"],x,omit,1)
    votes = [level.score(node,x,omit+[g],1) for g,node in net["votes"].items()]
    return dict(**value,votes=sum(m["delta"]>m["cost"] for m in votes),total=len(votes),
                minSupport=min(m["support"] for m in [value,*votes]))


def scenario(device="pc",left=89900):
    return dict(level.scenario(device,left),sameUid=True,lastCopy=True,scores=dict.fromkeys(SCORES,.99))


def choose(stage,x,value,view):
    """An abstention retains the baseline for scoring, never authorizes a physical sale."""
    s = state(stage,x)
    skip = dict(change=False,feasible=False,deviceInputs=0)
    if (type(view) is not dict or not all(view.get(k) is True for k in
            ("synthetic","canReady","sameFrame","reconciled","sameUid","lastCopy"))
            or any(view.get(k) is not False for k in ("offers","stopped"))
            or view.get("device") not in ("pc","adb") or type(view.get("left")) is not int
            or not isinstance(view.get("scores"),dict) or set(view["scores"])!=set(SCORES)
            or not all(type(v) in (int,float) and .95<=v<=1 for v in view["scores"].values())):
        return dict(skip,reason="review")
    clock = PrepClock()
    boss = s["round"]==14
    floor = clock.layout_reserve(0,boss=boss)
    reserve = clock._reserve_for("sell",boss) if stage=="swap" else floor
    scan = scan_window(False,s["round"],view["device"]=="pc","mode_multi_abyss",())
    need = round(1000*(clock.end_window(reserve,s["cap"],boss=boss)["nextSec"]+scan["scanSec"]))
    if view["left"]<=need:
        return dict(skip,reason="late",needMs=need)
    penalty = RULE["time"]*need/view["left"]+RULE["uncertainty"]*(1-min(view["scores"].values()))
    if stage=="swap":
        penalty += RULE["pairRisk"]*(s["otherCopies"]>1)+RULE["tierRisk"]*(s["otherTier"]>=5)
    change = (value["minSupport"]>=RULE["minSupport"] and value["total"]>=4
              and value["votes"]>=value["total"]*RULE["majority"] and value["delta"]>value["cost"]+penalty)
    return dict(change=change,feasible=True,reason="compare",deviceInputs=0,needMs=need,penalty=penalty)


def decide(models,x,next_observation,view,*,raw=False):
    """Read the second state through a callback only on the selected trajectory."""
    side = "original"
    trace = []
    for stage in STAGES:
        if stage=="end":
            later = next_observation()
            if later is None:
                break
            y,view = later
            x = [*x,*y]
        value = predict(models[stage],stage,x)
        decision = choose(stage,x,value,view)
        change = value["delta"]>0 if raw else decision["change"]
        trace.append(dict(stage=stage,value=value,decision=decision,change=change))
        if not change:
            break
        side = stage
    return dict(arm=side,trace=trace)
