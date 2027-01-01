"""Team-free R13 decision. Use only the current request and native no-team observations."""
from pathlib import Path
from math import asinh, sqrt
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_policy import Evidence, KINDS, action_veto, number
from ark_swap_complete import require, shortlist
import ark_swap_value as value
import ark_swap_context as base

VERSION="ark-swap-cost-3"
TARGETS=["main","entry","hidden","cores","damage","exchanges"]
RULE=dict(ridge=16.,minVotes=4,minChanges=3,lossLimit=.015,coreLimit=.10,
          minDelta=.005,damage=.12,core=.02,swap=.015,uncertainty=1.,seconds=.02,error=.4)


def observation(record,options):
    """No training greedy index, forecast from a second pass, team tensor or outcomes."""
    arms=shortlist(record)
    scores=record["logits"]
    n=len(scores)
    f=record["tf"][:32]
    require(len(f)==32 and all(number(i) for i in f) and number(record["value"])
            and record["ti"][3:6]==[13,1,0] and len(options)==n==len(record["options"])
            and all(i==opt["index"] for i,opt in enumerate(options)),"Malformed swap observation")
    return dict(arms=arms,options=options,desktop=max(range(n),key=scores.__getitem__),
                state=dict(expected=0,count=n,scores=scores,rows=[record["ly"][144*i:144*i+144] for i in range(n)]),
                features=dict(critic=record["value"],life=f[2],level=f[3],freeHand=f[9],capacity=f[10],
                    healers=f[11],deployed=f[16],lineup=asinh(f[18]),attack=asinh(f[19]),
                    lineupSurvival=asinh(f[20]),gear=f[23],overflow=f[26]))


def features(obs,index):
    """The reference for every target is to stop swapping at this step."""
    state=obs["state"]
    require(type(index) is int and 0<index<state["count"],"Expected a swap")
    x=value.vector(state,index)
    x.update(base.profile(obs["options"][index]))
    x.update(obs["features"])
    x.update(exchange=1.,top=float(index==obs["arms"]["top"]),native=float(index==obs["desktop"]),
             strength=float(index==obs["arms"]["strength"]))
    for name in ("score","logit","damage","survival","total","riskElite","riskGear","coreDelta"):
        x["risk."+name]=max(0.,min(1.,1.-x["critic"]))*x[name]
    require(all(number(v) for v in x.values()),"Invalid input")
    return x


def utility(y,cost):
    return (y["main"]+.5*y["entry"]+y["hidden"]+RULE["core"]*y["cores"]+
            RULE["damage"]*y["damage"]-cost*y["exchanges"])


def estimate(model,x,cost):
    require(model["version"]==VERSION and model["rule"]==RULE and model["features"]==list(x)
            and model["outputs"]==TARGETS and len(model["folds"])==5 and model["offline"] is True
            and model["deployed"] is False and number(cost) and cost>=RULE["swap"],"Wrong swap model")
    def predict(w):
        require(len(w)==len(x) and all(len(row)==len(TARGETS) and all(map(number,row)) for row in w),
                "Invalid weights")
        y={key:sum(v*row[j] for v,row in zip(x.values(),w)) for j,key in enumerate(TARGETS)}
        require(all(map(number,y.values())),"Invalid outcome")
        # The first substitution itself must occur before any follow-up.
        y["exchanges"]=max(1.,min(3.,y["exchanges"]))
        return y
    y=predict(model["weights"])
    held=[utility(predict(w),cost) for w in model["folds"]]
    mean=sum(held)/5
    se=sqrt(.8*sum((h-mean)**2 for h in held))
    gain=utility(y,cost)
    require(all(map(number,[se,gain,*held])),"Invalid utility")
    return dict(**y,gain=gain,se=se,votes=sum(h>0 for h in held),margin=gain-RULE["uncertainty"]*se)


def veto(option,y,support):
    risks=option["risks"]
    if risks["removesLastCore"]:
        return "last-core"
    if min(y["main"],y["entry"]) < -RULE["lossLimit"]:
        return "progress"
    if y["cores"] < -RULE["coreLimit"]:
        return "formation"
    if support<RULE["minChanges"] or y["votes"]<RULE["minVotes"]:
        return "support"
    if y["margin"]<=RULE["minDelta"]:
        return "uncertain"
    return None


def choose(model,obs,cost=RULE["swap"]):
    estimates=[]
    for i in sorted(set(obs["arms"].values())-{0}):
        y=estimate(model,features(obs,i),cost)
        estimates.append(dict(index=i,**y,veto=veto(obs["options"][i],y,model["recoveries"])))
    winner=max((e for e in estimates if e["veto"] is None),key=lambda x:x["margin"],default=None)
    return dict(index=winner["index"] if winner else 0,estimates=estimates,cost=cost)


def advise(model,obs,*,own,remaining,reserve,sale_free,rewards_clear,verified_uids,evidence):
    """Only advise one verified swap. Re-read after a move. Never invoke an input device."""
    if own is not True or not all(number(x) and x>0 for x in (remaining,reserve)):
        return dict(decision="stop",reason="turn-or-clock")
    if remaining<=reserve:
        return dict(decision="hold",reason="reserve")
    if sale_free is not True or rewards_clear is not True:
        return dict(decision="hold",reason="unresolved-inventory")
    if (not isinstance(verified_uids,tuple) or len(verified_uids)!=2 or verified_uids[0]==verified_uids[1]
            or not all(type(uid) is int and uid>0 for uid in verified_uids)
            or not isinstance(evidence,Evidence) or evidence.identity_verified is not True):
        return dict(decision="hold",reason="identity")
    slack=remaining-reserve
    blocked=action_veto(KINDS.index("field"),evidence,slack=slack)
    if blocked:
        return dict(decision="hold",reason=blocked)
    cost=RULE["swap"]+RULE["seconds"]*evidence.seconds/slack+RULE["error"]*(1.-evidence.confidence)
    pick=choose(model,obs,cost)
    if not pick["index"]:
        return dict(decision="hold",reason="stay",cost=cost)
    target=obs["options"][pick["index"]]
    if verified_uids!=(target["incoming"]["uid"],target["outgoing"]["uid"]):
        return dict(decision="hold",reason="different-target")
    return dict(decision="review",index=pick["index"],cost=cost)
