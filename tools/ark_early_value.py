"""Paired outcome estimates on pre-action contexts. Advisory only, without device input."""
from math import fsum
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_policy import Evidence, action_veto, number
from ark_early_point import offer, require

VERSION = "ark-court-early-1"
ARMS = ("buy","retain","end")
TARGETS = ("gain","loss","win","hid","lastSale","pressure","steps","fieldNow")
RULE = dict(prior=36,minVotes=4,minRecoveries=3,margin=.005,lossWeight=1.25,
            maxSale=.08,maxPressure=.015,maxRegression=.008,stepCost=.0003,
            uncertaintyCost=.12,clockCost=.015)
BIND = ("slot","code","price","gold","room","round","owned","level","free")


def observation(q):
    item = offer(q,q["alternative"])
    fields = {k:q[k] for k in ("gold","room","round","level","free","distinct","life","pending")}
    return dict(fields,**{k:item[k] for k in ("slot","code","price","owned","merge")})


def groups(o):
    require(all(type(o[k]) is int and o[k]>=0 for k in (*BIND,"distinct","life"))
            and o["round"] in (10,11) and 0<o["room"]<=10 and o["slot"]<8
            and 0<o["code"] and o["gold"]>=o["price"] and type(o["merge"]) is bool
            and 1<=o["level"]<=6 and o["distinct"]<=4,"Invalid observed shelf")
    return ("all",f'round/{o["round"]}',f'core/{o["code"]}',
            f'life/{o["life"]<=10}',f'budget/{o["free"]>0}/{o["gold"]-o["price"]>=3}',
            f'space/{o["room"]==1}/{o["owned"]>0}',f'formation/{o["distinct"]>0}/{o["level"]==6}')


def estimate(head,keys):
    # Each cell shrinks toward the overall paired rate. The six overlapping
    # partitions vote by averaging estimates, never by adding sample counts.
    def rate(k):
        total,n = head["all"][k]
        require(type(n) is int and n>0 and number(total),"No global labels")
        prior = total/n
        def partial(key):
            v,m = head.get(key,{}).get(k,(0,0))
            require(type(m) is int and 0<=m<=n and number(v),"Bad conditional labels")
            return (v+RULE["prior"]*prior)/(m+RULE["prior"])
        return fsum(partial(key) for key in keys[1:])/(len(keys)-1)
    return {k:rate(k) for k in TARGETS}


def score(y):
    return (y["gain"]-RULE["lossWeight"]*y["loss"] + .25*y["win"] + .1*y["hid"]
            - .05*max(0.,y["lastSale"]) - .25*max(0.,y["pressure"])
            - RULE["stepCost"]*max(0.,y["steps"]))


def predict(heads,keys):
    require(len(heads)==6,"Missing leave-one-roster-out estimates")
    y,*folds = [estimate(h,keys) for h in heads]
    votes = sum(score(f)>0 for f in folds)
    value = score(y)
    if heads[0]["all"]["gain"][0] < RULE["minRecoveries"]:
        reason = "few-recoveries"
    elif min(y["win"],y["hid"]) < -RULE["maxRegression"]:
        reason = "progress"
    elif y["lastSale"]>RULE["maxSale"]:
        reason = "last-copy"
    elif y["pressure"]>RULE["maxPressure"]:
        reason = "action-limit"
    elif votes<RULE["minVotes"] or value<=RULE["margin"]:
        reason = "uncertain"
    else:
        reason = None
    return dict(value=value,votes=votes,effects=y,veto=reason)


def choose(model,obs):
    require(model["version"]==VERSION and model["offline"] is True and model["rule"]==RULE
            and set(model["heads"])==set(ARMS),"Unrecognized estimates")
    keys = groups(obs)
    scores = {a:predict(model["heads"][a],keys) for a in ARMS}
    valid = [a for a in ARMS if scores[a]["veto"] is None and obs.get("pending") is False]
    return dict(arm=max(valid,key=lambda a:scores[a]["value"],default="refresh"),scores=scores)


def advise(model,obs,*,own,remaining,reserve,settled,shelf,evidence,protected=False,sale_pending=None):
    """No action unless identity, balance, turn, receipt and the Ready reserve all agree."""
    if own is not True or not all(number(v) and v>0 for v in (remaining,reserve)):
        return dict(decision="stop",reason="turn-or-clock")
    slack = remaining-reserve
    if slack<=0:
        return dict(decision="hold",reason="reserve")
    if settled is not True or sale_pending is not False or obs.get("pending") is not False:
        return dict(decision="hold",reason="unresolved-trade")
    if (type(shelf) is not tuple or not all(type(x) is int for x in shelf)
            or shelf!=tuple(obs.get(k) for k in BIND)):
        return dict(decision="recheck",reason="shelf")
    try:
        pick = choose(model,obs)
    except (ValueError,KeyError,IndexError,TypeError,ArithmeticError):
        return dict(decision="recheck",reason="invalid-observation-or-estimate")
    arm = pick["arm"]
    if arm=="refresh":
        return dict(decision="hold",reason="no-supported-change")
    if arm=="retain" and protected is not True:
        return dict(decision="hold",reason="protection-unavailable")
    kind = "buy" if arm=="retain" else arm
    ev = evidence.get(kind) if isinstance(evidence,dict) else None
    veto = action_veto(1 if kind=="buy" else 0,ev,slack=slack)
    if veto or not isinstance(ev,Evidence) or ev.identity_verified is not True:
        return dict(decision="recheck",reason=veto or "identity")
    cost = RULE["clockCost"]*ev.seconds/slack + RULE["uncertaintyCost"]*(1.-ev.confidence)
    if pick["scores"][arm]["value"]-cost<=RULE["margin"]:
        return dict(decision="hold",reason="execution-cost")
    return dict(decision="review",arm=arm,cost=cost)


def sale_veto(evidence,*,slack,protected_family):
    """No purchase grants permission to sell. Recheck identity for every later sale."""
    reason = action_veto(2,evidence,slack=slack)
    if reason:
        return reason
    if protected_family is not False:
        return "protected-or-unbound"
    return None
