"""Pre-decision features, outcome ranking and abstention for an R13 roster change."""
from math import asinh, isfinite, sqrt
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_hidden_features import _rows
from ark_policy import KINDS, action_veto, number
import ark_swap_roster as roster
import ark_swap_value as prior

VERSION = "ark-swap-context-2"
TARGETS = ["main","entry","hidden","coreCount"]
RULE = dict(ridge=12.,minimum=.025,maxDrop=.015,coreDrop=.10,minimumVotes=4,
            uncertainty=1.,minRecovered=3,rosters=5)
JOBS = ("CASTER","SNIPER","SPECIAL","WARRIOR","TANK","PIONEER","SUPPORT","MEDIC")


def observe(folder):
    """Read only the acting seat's first R13 swap and its current global token."""
    state = prior.extract(folder)
    if state is None:
        return None
    decision = roster.extract(folder,state)
    step = state["step"]
    ptr = sum((folder/"tn.u8").read_bytes()[:step])
    header, = _rows(folder,"ti.i16","12h",ptr,1)
    global_, = _rows(folder,"tf.f16","32e",ptr,1)
    mates = _rows(folder,"tmf.f16","64e",3*step,3)
    (value,), = _rows(folder,"value.f32","f",step,1)
    if (header[0]!=0 or header[3:6]!=(13,1,0) or not isfinite(value)
            or not all(isfinite(x) for line in mates for x in line)
            or not all(isfinite(x) for x in global_)):
        raise ValueError("Wrong round or nonfinite observation")
    # A critic score is a contemporaneous network output, never OCR confidence.
    context = dict(critic=value,life=global_[2],level=global_[3],freeHand=global_[9],
                   healers=global_[11],capacity=global_[10],deployed=global_[16],
                   lineup=asinh(global_[18]),attack=asinh(global_[19]),lineupSurvival=asinh(global_[20]),
                   gear=global_[23],overflow=global_[26],mates=sum(m[53] for m in mates)/3,
                   teamLayers=asinh(sum(m[j] for m in mates for j in range(0,52,2) if m[j+1])/20))
    arms = prior.options(state["scores"],[q[134] for q in state["rows"]],state["expected"])
    return dict(state=state,arms=arms,context=context,options=decision["options"])


def profile(option):
    inc, out = option["incoming"],option["outgoing"]
    risks = option["risks"]
    x = {k:float(risks[k]) for k in ("removesLastCore","benchesElite","benchesEquipped","sameBase","coreDelta")}
    x.update(inCore=float(bool(inc and inc["core"])),outCore=float(bool(out and out["core"])),
             inCopies=asinh(inc["fieldCopies"]) if inc else 0.,
             outCopies=asinh(out["fieldCopies"]-1) if out else 0.)
    for job in JOBS:
        x[job] = int(bool(inc and inc["profession"]==job))-int(bool(out and out["profession"]==job))
    return x


def inputs(obs,index):
    state = obs["state"]
    if type(index) is not int or index not in obs["arms"].values():
        raise ValueError("Unsupported swap")
    best = state["expected"]
    x = prior.vector(state,index)
    src, dest = (profile(obs["options"][k]) for k in (best,index))
    x.update({key:dest[key]-src[key] for key in src})
    x.update(change=1.,runner=float(index==obs["arms"]["runner"]),
             strength=float(index==obs["arms"]["strength"]))
    # Vary the cost of changing an already favourable opening. A critic can
    # exceed one, so keep the signed value as well as the bounded shortfall.
    if set(x).intersection(obs["context"]):
        raise ValueError("State would obscure an action delta")
    x.update(obs["context"])
    gap = max(0.,min(1.,1.-x["critic"]))
    x["shortfall"] = gap
    for key in ("logit","score","damage","survival","total","riskElite","riskGear","coreDelta","stay"):
        x["risk."+key]=gap*x[key]
    if not all(number(xi) for xi in x.values()):
        raise ValueError("Bad feature")
    return x


def score(model,x):
    if (model["version"]!=VERSION or model["features"]!=list(x) or model["outputs"]!=TARGETS
            or model["offline"] is not True or model["deployed"] is not False or model["rule"]!=RULE
            or len(model["folds"])!=RULE["rosters"]):
        raise ValueError("Incompatible context model")
    def dot(w):
        if (len(w)!=len(x) or any(len(row)!=len(TARGETS) or not all(map(number,row)) for row in w)):
            raise ValueError("Bad context weights")
        return [sum(v*row[i] for v,row in zip(x.values(),w)) for i in range(len(TARGETS))]
    main,entry,hidden,core = dot(model["weights"])
    held = [dot(w)[2] for w in model["folds"]]
    n=len(held)
    mean=sum(held)/n
    se=sqrt((n-1)/n*sum((v-mean)**2 for v in held))
    if not all(number(v) for v in [main,entry,hidden,core,se,*held]):
        raise ValueError("Nonfinite score")
    return dict(main=main,entry=entry,hidden=hidden,core=core,se=se,votes=sum(v>0 for v in held))


def veto(option,estimate,support):
    if option["risks"]["removesLastCore"]:
        return "last-core"
    if min(estimate["main"],estimate["entry"]) < -RULE["maxDrop"]:
        return "progress"
    if estimate["core"] < -RULE["coreDrop"]:
        return "formation"
    if support<RULE["minRecovered"] or estimate["votes"]<RULE["minimumVotes"]:
        return "support"
    if estimate["hidden"]<=max(RULE["minimum"],RULE["uncertainty"]*estimate["se"]):
        return "uncertain"
    return None


def choose(model,obs):
    """Compare two prespecified alternatives, preserving the exact greedy fallback."""
    if obs is None:
        return None
    state=obs["state"]
    estimates=[]
    for idx in sorted(set(obs["arms"].values())):
        e=score(model,inputs(obs,idx))
        blocked=veto(obs["options"][idx],e,model["recovered"])
        estimates.append(dict(index=idx,veto=blocked,**e))
    best=max((x for x in estimates if x["veto"] is None),
             key=lambda x:x["hidden"]-x["se"],default=None)
    return dict(step=state["step"],round=13,count=state["count"],expected=state["expected"],
                alternative=best["index"] if best else state["expected"],estimates=estimates)


def advise(model,obs,*,own,remaining,reserve,sale_free,observation,identity_checked):
    """A review suggestion only. No controller API or proxy for a real screen."""
    if own is not True or not all(number(x) and x>0 for x in (remaining,reserve)):
        return dict(decision="stop",reason="turn-or-clock")
    if remaining<=reserve:
        return dict(decision="hold",reason="reserve")
    if sale_free is not True:
        return dict(decision="hold",reason="sale-risk")
    blocked=action_veto(KINDS.index("field"),observation,slack=remaining-reserve)
    if blocked:
        return dict(decision="hold",reason=blocked)
    if observation.identity_verified is not True or identity_checked is not True:
        return dict(decision="hold",reason="identity")
    pick=choose(model,obs)
    if pick is None or pick["alternative"]==pick["expected"]:
        return dict(decision="hold",reason="retain-policy")
    return dict(decision="review",index=pick["alternative"])
