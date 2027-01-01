"""Read-only ranking of R15 combat previews. No live dispatch or outcome access."""
from math import fsum, sqrt

from ark_policy import Evidence, number

VERSION = "ark-scout-1"
RULE = dict(ridge=1.5, minSaves=3, minVotes=4, margin=.018, moveCost=.004, lossCost=1.25)
NAMES = ("killDelta","damageRate","floor","ownDamage","poorSide","gain","regression",
         "spread","rescuedAll","noWinBefore","moves","single")
HEADS = ("save","loss","progress")


def balanced(ways,values):
    """One vote per possible (partner, side), even with three survivors."""
    values = list(values)
    if type(ways) is not int or ways not in (1,2,4,6) or len(values)!=6:
        raise ValueError("Invalid pairing schedule")
    return [fsum(values[j::ways])/len(values[j::ways]) for j in range(ways)]


def features(before, after, ways):
    """Only move cost and the six paired probes. Never a seed or seat identity."""
    a,b = before["trials"],after["trials"]
    if len(a)!=6 or len(b)!=6 or type(after["moved"]) is not int or after["moved"]<=0:
        raise ValueError("Invalid forecast")
    def mean(v):
        return fsum(balanced(ways,v))/ways
    def values(v):
        return [min(1.5,x[0]) for x in v]
    def worst_half(v):
        groups = balanced(ways,v)
        if ways==1:
            return groups[0]
        return min(fsum(groups[:ways//2]),fsum(groups[ways//2:]))/(ways//2)
    u,v = values(a),values(b)
    kill = [y[1]-x[1] for x,y in zip(a,b)]
    delta = [y-x for x,y in zip(u,v)]
    dif = mean(kill)
    return [dif,mean(delta),min(v)-min(u),mean(y[2]-x[2] for x,y in zip(a,b)),
            worst_half(v)-worst_half(u),mean(max(q,0) for q in kill),mean(min(q,0) for q in kill),
            sqrt(mean((z-mean(delta))**2 for z in delta)),dif*int(all(t[1] for t in b)),
            dif*int(not any(t[1] for t in a)),after["moved"]/8,int(after["kind"]=="single")]


def estimate(weights,x):
    if len(x)!=len(NAMES) or len(weights)!=len(x) or not all(number(a) for a in x):
        raise ValueError("Invalid model width")
    if not all(len(w)==len(HEADS) and all(number(a) for a in w) for w in weights):
        raise ValueError("Invalid model weight")
    save,loss,progress = [fsum(w[j]*a for w,a in zip(weights,x)) for j in range(len(HEADS))]
    return max(0.,save)-RULE["lossCost"]*max(0.,loss)+.08*progress


def choose(model,observation):
    if (model.get("version")!=VERSION or model["rules"]!=RULE or model["features"]!=list(NAMES)
            or model["heads"]!=list(HEADS) or len(model["folds"])!=5
            or model.get("offline") is not True or model.get("deployed") is not False):
        raise ValueError("Unverified scorer")
    options = observation["options"]
    base = options[0]
    if base["kind"]!="keep" or base["moved"]!=0:
        raise ValueError("Missing unmodified board")
    ranking = []
    for j,candidate in enumerate(options[1:],1):
        x = features(base,candidate,observation["ways"])
        cost = RULE["moveCost"]*candidate["moved"]
        votes = sum(estimate(w,x)>cost for w in model["folds"])
        effect = estimate(model["weights"],x)
        score = effect-cost
        veto = None
        if model["saves"]<RULE["minSaves"]:
            veto = "support"
        elif x[0]<=0 or x[6]<0:
            veto = "probe-risk"
        elif votes<RULE["minVotes"] or score<=RULE["margin"]:
            veto = "uncertain"
        ranking.append(dict(index=j,score=score,votes=votes,delta=x[0],veto=veto,
                            kind=candidate["kind"],moved=candidate["moved"]))
    legal = [r for r in ranking if not r["veto"]]
    best = max(legal,key=lambda r:(r["score"],-r["moved"],-r["index"]))["index"] if legal else 0
    # Fixed comparators are diagnostic only. A tie preserves the original.
    probe = max([0]+[r["index"] for r in ranking],key=lambda j:(
        fsum(balanced(observation["ways"],(t[1] for t in options[j]["trials"]))),-options[j]["moved"]))
    return dict(index=best,probe=probe,ranking=ranking)


def review(decision, *, own, same, settled, pending_sale, sale_required, elapsed, remaining,
           reserve, age, evidence):
    """Review requires a new board after planning. Debit planning time only once.

    remaining is the captured budget at the START of planning. elapsed covers
    the whole search up to the fresh board. evidence.seconds covers all planned
    operations, verification and recovery. This never grants input authority.
    """
    if own is not True or not all(number(v) and v>0 for v in (remaining,reserve)):
        return "stop"
    if settled is not True or pending_sale is not False or sale_required is not False:
        return "hold"
    if (same is not True or not number(age) or not 0<=age<1 or not number(elapsed) or elapsed<=0
            or not isinstance(evidence,Evidence) or evidence.identity_verified is not True
            or evidence.conflict is not False or not number(evidence.confidence)
            or not .95<=evidence.confidence<=1 or not number(evidence.seconds) or evidence.seconds<=0):
        return "recheck"
    slack = remaining-reserve-elapsed-age
    i = decision["index"]
    if slack<=evidence.seconds or not i:
        return "hold"
    if type(i) is not int or not 0<i<=len(decision["ranking"]):
        return "stop"
    row = decision["ranking"][i-1]
    if (row["index"]!=i or row["veto"] is not None or not number(row["score"])
            or row["votes"]<RULE["minVotes"] or row["delta"]<=0):
        return "hold"
    cost = .4*(1.-evidence.confidence)+.05*evidence.seconds/slack
    return "review" if row["score"]-cost>RULE["margin"] else "hold"
