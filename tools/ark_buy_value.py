"""R12 offline action values. Never submit a trade or Ready from this module."""
from math import sqrt
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_policy import Evidence, action_veto, number
from ark_buy_point import _amount, _inputs, require, catalog, describe

VERSION = "ark-r12-economy-1"
ARMS = ("buy","end")
TARGETS = ("win","hid","hcl","field","lastSale","cores","sales","steps")
RULE = dict(ridge=12.,minGains=3,minVotes=4,lossLimit=.01,minClear=.005,
            maxLastSale=.05,coreWeight=.01,saleWeight=.12,timeWeight=.02,errorWeight=.4)
NAMES = ("bias","life","level","funds","room","lastSlot","freeRefresh","rosterFill",
         "price","left","copies","hasElite","selfMerge","tier","cores","equipped",
         "healers","core1","core2","core3","core4")


def observation(folder,row):
    """Bind features to the shelf and its legal candidates. No terminal or future inputs."""
    book = catalog()
    mark = describe(folder,row["step"],book)
    require(all(row[k]==v for k,v in mark.items()),"Changed observation")
    _,tf,_,ptr,_,_,_,_ = _inputs(folder,row["step"])
    g = tf[0]
    t = tf[ptr[mark["alternative"]][0]]
    tags = sorted(set(book.values()))
    require(len(tags)==4 and mark["name"] in tags and t[8] in (0,1) and t[10] in (0,1),
            "Invalid court or card")
    x = [1.,g[2],g[3],g[1],g[9],int(mark["room"]==1),g[5],g[16],t[2],
         (mark["gold"]-mark["price"])/20,mark["owned"]/2,t[8],t[10],t[6],
         mark["distinct"]/4,g[23],g[11],*(int(mark["name"]==name) for name in tags)]
    require(len(x)==len(NAMES) and all(map(number,x)), "Bad economy features")
    return dict(x=x,slot=mark["slot"],code=mark["code"],gold=mark["gold"],price=mark["price"],
                room=mark["room"],pending=bool(_amount(g[17],2) or _amount(g[26],5)))


def net(y):
    # The hidden win itself must improve. Secondary measures may veto, not buy a win.
    return (y["hcl"] + min(0.,y["win"]) + .5*min(0.,y["hid"]) +
            RULE["coreWeight"]*min(0.,y["cores"]) - RULE["saleWeight"]*max(0.,y["lastSale"]))


def predict(model,obs,arm):
    require(model.get("version")==VERSION and model.get("offline") is True and
            model.get("deployed") is False and model.get("rule")==RULE and
            model.get("targets")==list(TARGETS) and model.get("features")==list(NAMES)
            and arm in ARMS,"Unsupported model")
    head = model["heads"][arm]
    values = obs["x"]
    require(len(values)==len(NAMES) and all(map(number,values)) and len(head["folds"])==5 and
            type(head["gains"]) is int and head["gains"]>=0, "Bad prediction inputs")
    def estimate(w):
        require(len(w)==len(values) and all(len(a)==len(TARGETS) and all(map(number,a)) for a in w),
                "Invalid weights")
        y = {k:sum(v*a[j] for a,v in zip(w,values)) for j,k in enumerate(TARGETS)}
        require(all(map(number,y.values())),"Non-finite result")
        return y
    y = estimate(head["weights"])
    scores = [net(estimate(w)) for w in head["folds"]]
    avg = sum(scores)/len(scores)
    uncertainty = sqrt(.8*sum((v-avg)**2 for v in scores))
    margin = net(y)-uncertainty
    require(number(margin),"Invalid margin")
    votes = sum(v>0 for v in scores)
    if head["gains"]<RULE["minGains"]:
        reason = "insufficient-recoveries"
    elif votes<RULE["minVotes"] or margin<=RULE["minClear"]:
        reason = "uncertain-benefit"
    elif min(y["win"],y["hid"]) < -RULE["lossLimit"]:
        reason = "progress-risk"
    elif y["lastSale"] > RULE["maxLastSale"]:
        reason = "last-copy-risk"
    else:
        reason = None
    return dict(delta=y,votes=votes,margin=margin,veto=reason)


def choose(model,obs):
    scores = {a:predict(model,obs,a) for a in ARMS}
    legal = [a for a in ARMS if scores[a]["veto"] is None and obs.get("pending") is False]
    best = max(legal,key=lambda a:scores[a]["margin"],default="refresh")
    return dict(arm=best,scores=scores)


def advise(model,obs,*,own,remaining,reserve,settled,sale_free,shelf,evidence):
    """Recommend for review only. Refresh is the control, never an automatic fallback input."""
    if own is not True or not all(number(v) and v>0 for v in (remaining,reserve)):
        return dict(decision="stop",reason="turn-or-clock")
    slack = remaining-reserve
    if slack<=0:
        return dict(decision="hold",reason="reserve")
    if settled is not True or sale_free is not True or obs.get("pending") is not False:
        return dict(decision="hold",reason="unresolved-trade")
    binding = tuple(obs[k] for k in ("slot","code","price","gold","room"))
    if (type(shelf) is not tuple or not all(type(i) is int for i in shelf+binding) or shelf!=binding
            or not 0<=shelf[0]<8 or shelf[1]<=0 or not 0<=shelf[2]<=shelf[3] or not 1<=shelf[4]<=10):
        return dict(decision="recheck",reason="shelf")
    if not isinstance(evidence,dict):
        return dict(decision="recheck",reason="missing-observation")
    pick = choose(model,obs)
    arm = pick["arm"]
    for a in dict.fromkeys(("refresh",arm)):
        ev = evidence.get(a)
        veto = action_veto({"refresh":3,"buy":1,"end":0}[a],ev,slack=slack)
        if veto or not isinstance(ev,Evidence) or ev.identity_verified is not True:
            return dict(decision="recheck",reason=veto or "identity")
    if arm=="refresh":
        return dict(decision="hold",reason="no-supported-change")
    ev = evidence[arm]
    cost = RULE["timeWeight"]*ev.seconds/slack + RULE["errorWeight"]*(1.-ev.confidence)
    if pick["scores"][arm]["margin"]-cost<=RULE["minClear"]:
        return dict(decision="hold",reason="execution-cost")
    return dict(decision="review",arm=arm,cost=cost)
