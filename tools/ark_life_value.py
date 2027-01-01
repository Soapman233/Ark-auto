"""Offline action values for low-life shops. Only pre-decision information is scored."""
from math import fsum
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_policy import Evidence, action_veto, number

VERSION = "ark-survival-1"
DIY = frozenset((*range(249,261),*range(301,313)))  # pinned act3autochess-v3_1_1 catalog
KINDS = {"end":0,"buy":1,"level":4}
TARGETS = ("clear","lose","main","hidden","next","r14","coreSale","churn","field","steps")
FEATURES = ("bias","critical","health","round","late","funds","rich","level","healers","crowded",
            "handFull","deployOpen","readyToLevel","free","cost","after","tier","highTier","medic",
            "needMedic","duplicate","merge","elite","criticalRich","lateRich","tierAtRisk","hasStrongCard")
RULE = dict(ridge=5.,loss=1.25,margin=.02,minSupport=18,minGains=2,minVotes=4,
            maxMainRisk=.025,maxEntryRisk=.035,maxDeathRisk=.04,maxCoreSale=.05,
            confidenceCost=.3,clockCost=.06)
COMMON = ("round","life","gold","room","level","upgrade","free","healers","units","capacity")


def check(yes):
    if not yes:
        raise ValueError("Invalid observation or estimator")


def observation(q):
    """Whitelist the live features. Seed, team, step, outcome, grade and logits are excluded."""
    fields = ("index","kind","code","slot","price","tier","normal","elite","merge","medic")
    o = {k:q[k] for k in COMMON}
    o["choices"] = [{k:c[k] for k in fields} for c in q["choices"]]
    return o


def validate(o):
    check(all(type(o[k]) is int and o[k]>=0 for k in COMMON)
          and 8<=o["round"]<=13 and 0<o["life"]<=10 and 0<o["level"]<=6 and o["room"]<=10
          and len(o["choices"])<=10)
    indices,slots = set(),set()
    for c in o["choices"]:
        check(c["kind"] in KINDS and all(type(c[k]) is int and c[k]>=0
              for k in ("index","price","tier","normal"))
              and all(type(c[k]) is bool for k in ("elite","merge","medic"))
              and c["index"] not in indices and c["price"]<=o["gold"])
        indices.add(c["index"])
        if c["kind"]=="buy":
            check(type(c["code"]) is int and c["code"]>0 and type(c["slot"]) is int
                  and 0<=c["slot"]<8 and c["slot"] not in slots and 1<=c["tier"]<=6)
            slots.add(c["slot"])
        else:
            check(c["slot"] is None and c["code"] is None and c["tier"]==0
                  and not (c["elite"] or c["merge"] or c["normal"] or c["medic"])
                  and (c["price"]==0 if c["kind"]=="end" else c["price"]==o["upgrade"] and o["level"]<6))
    check(sum(c["kind"]=="end" for c in o["choices"])==1 and
          sum(c["kind"]=="level" for c in o["choices"])<=1)


def features(o,c):
    critical = o["life"]<=5
    rich = o["gold"]>=10
    late = o["round"]>=12
    tier = c["tier"]/6
    return [1.,int(critical),o["life"]/10,(o["round"]-8)/5,int(late),o["gold"]/20,int(rich),o["level"]/6,
            min(o["healers"],3)/3,int(o["room"]<=1),int(o["room"]==0),int(o["units"]<o["capacity"]),
            int(o["level"]<6 and o["gold"]>=o["upgrade"]),int(o["free"]>0),c["price"]/10,
            (o["gold"]-c["price"])/20,tier,int(c["tier"]>=4),int(c["medic"]),
            int(c["medic"] and o["healers"]==0),int(c["normal"]>0),int(c["merge"]),int(c["elite"]),
            int(critical and rich),int(late and rich),tier*critical,int(any(v["tier"]>=4 for v in o["choices"]))]


def effect(weights,x):
    check(len(weights)==len(x) and len(x)>=len(FEATURES) and all(len(w)==len(TARGETS) for w in weights))
    result = {k:fsum(w[j]*v for w,v in zip(weights,x)) for j,k in enumerate(TARGETS)}
    check(all(map(number,result.values())))
    return result


def value(y):
    # Explicitly keep survival and shared settlement separate in training and reporting.
    return (max(0,y["clear"])-RULE["loss"]*max(0,y["lose"])+.35*y["main"]+.15*y["hidden"]
            +.25*y["next"]+.15*y["r14"]-.15*max(0,y["coreSale"])-.04*max(0,y["churn"])
            +.01*y["field"]-.0005*max(0,y["steps"]))


def score(head,o,c,extra=()):
    x = features(o,c)+list(extra)
    y = effect(head["weights"],x)
    check(len(head["folds"])==5)
    votes = sum(value(effect(w,x))>0 for w in head["folds"])
    gain = value(y)
    if head["support"]<RULE["minSupport"] or head["saves"]<RULE["minGains"]:
        veto = "coverage"
    elif c["kind"]=="buy" and (c["code"] in DIY or o["room"]==0 or c["elite"] or c["merge"]):
        veto = "inventory"
    elif c["kind"]=="end" and o["life"]<=5 and o["gold"]>=10:
        veto = "critical-budget"
    elif y["main"] < -RULE["maxMainRisk"] or y["hidden"] < -RULE["maxEntryRisk"]:
        veto = "progress"
    elif min(y["next"],y["r14"]) < -RULE["maxDeathRisk"]:
        veto = "survival"
    elif y["coreSale"]>RULE["maxCoreSale"]:
        veto = "last-core"
    elif votes<RULE["minVotes"] or gain<=RULE["margin"]:
        veto = "uncertain"
    else:
        veto = None
    return dict(index=c["index"],kind=c["kind"],gain=gain,votes=votes,effects=y,veto=veto)


def choose(model,o):
    validate(o)
    check(model["version"]==VERSION and model["offline"] is True and model["rule"]==RULE
          and model["features"]==list(FEATURES) and model["targets"]==list(TARGETS))
    scores = [score(model["heads"][c["kind"]],o,c) for c in o["choices"]]
    selected = max((s for s in scores if s["veto"] is None),key=lambda s:s["gain"],default=None)
    return dict(index=selected["index"] if selected else None,
                kind=selected["kind"] if selected else "refresh",scores=scores)


def advise(model,obs,*,reread,own,settled,pendingSale,seconds,reserve,evidence,frameAge):
    """Only returns a review proposal. Recheck the whole shop and never fall back to a tap."""
    if own is not True or not all(number(v) and v>0 for v in (seconds,reserve)):
        return dict(decision="stop",reason="ownership-or-clock")
    if settled is not True or pendingSale is not False:
        return dict(decision="hold",reason="pending-trade")
    if not number(frameAge) or not 0<=frameAge<1:
        return dict(decision="recheck",reason="stale")
    slack = seconds-reserve-frameAge
    if slack<=0:
        return dict(decision="hold",reason="ready-reserve")
    try:
        validate(reread)
        check(obs==reread)
        pick = choose(model,obs)
    except (TypeError,KeyError,ValueError,ArithmeticError,IndexError):
        return dict(decision="recheck",reason="unbound")
    if pick["index"] is None:
        return dict(decision="hold",reason="no-supported-change")
    ev = evidence.get(pick["index"]) if isinstance(evidence,dict) else None
    reason = action_veto(KINDS[pick["kind"]],ev,slack=slack)
    if reason or not isinstance(ev,Evidence) or ev.identity_verified is not True:
        return dict(decision="recheck",reason=reason or "identity")
    cost = RULE["confidenceCost"]*(1-ev.confidence)+RULE["clockCost"]*ev.seconds/slack
    best, = [s for s in pick["scores"] if s["index"]==pick["index"]]
    if best["gain"]-cost<=RULE["margin"]:
        return dict(decision="hold",reason="execution-cost")
    return dict(decision="review",kind=pick["kind"],index=pick["index"],cost=cost)
