"""First R13 stay/swap ranking. Never consult settlement while proposing a choice."""
from math import asinh, isfinite, sqrt
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_hidden_features import BONDS, LAYOUT, SWAP
from ark_hidden_swap import options
from ark_policy import number, action_veto, KINDS

VERSION="ark-swap-1"
OUTPUTS=["main","entry","clear"]
EXTRA=["total","initial","tiersUp","tiersDown","score","damage","survival","inElite",
       "outElite","inItems","outItems","tierGain","priorSwaps","stay"]
RULE=dict(minGain=.10,maxDrop=.025,ridge=12.,rosters=5)


def extract(folder):
    # Only the first seat, first swap, before any choice. Later histories can
    # have a different number of decisions after the replacement.
    count=0
    k=0
    last=-1
    with (folder/"round.i16").open("rb") as rounds,(folder/"kc.i32").open("rb") as lengths, \
         (folder/"ct.u8").open("rb") as types:
        step=0
        while r:=rounds.read(2):
            rnd,=struct.unpack("<h",r)
            if rnd<last or rnd>13:
                return None
            last=rnd
            n,=struct.unpack("<i",lengths.read(4))
            if not 1<=n<=65535:
                raise ValueError("Bad action count")
            ct=types.read(n)
            if len(ct)!=n:
                raise ValueError("Missing action types")
            if rnd==13 and SWAP in ct:
                if ct!=bytes([SWAP])*n or not 2<=n<=8:
                    raise ValueError("Invalid swap candidates")
                with (folder/"lg.f32").open("rb") as logits,(folder/"ly.f16").open("rb") as layers:
                    logits.seek(k*4)
                    scores=struct.unpack("<"+str(n)+"f",logits.read(n*4))
                    layers.seek(count*288)
                    rows=[struct.unpack("<144e",layers.read(288)) for _ in range(n)]
                if (not all(map(isfinite,scores)) or any(not all(map(isfinite,row))
                        or row[142]!=0 or row[143]!=(i==0) for i,row in enumerate(rows))):
                    raise ValueError("Invalid first swap")
                best=max(range(n),key=scores.__getitem__)
                return dict(step=step,count=n,expected=best,scores=scores,rows=rows)
            count+=ct.count(LAYOUT)+ct.count(SWAP)
            k+=n
            step+=1
    raise ValueError("No seat boundary")


def vector(state,index):
    """Pairwise deltas. The signed asinh compresses large layer and score gaps."""
    best=state["expected"]
    a=state["rows"][best]
    b=state["rows"][index]
    out=dict(logit=asinh(state["scores"][index]-state["scores"][best]))
    for k,name in enumerate(EXTRA,130):
        if k not in (131,142):
            out[name]=asinh(b[k]-a[k])
    for j,key in enumerate(("predicted","position","tier","active","affected")):
        values=[b[j*26+i]-a[j*26+i] for i in range(len(BONDS))]
        out[key+"Plus"]=asinh(sum(max(0.,x) for x in values))
        out[key+"Minus"]=asinh(sum(min(0.,x) for x in values))
    out["riskElite"]=b[138]-b[137]-a[138]+a[137]
    out["riskGear"]=b[140]-b[139]-a[140]+a[139]
    out["scaledTotal"]=out["total"]*asinh(a[131]/100.)
    return out


def choose(model,state):
    if state is None:
        return None
    if (model["version"]!=VERSION or model["rule"]!=RULE or model["outputs"]!=OUTPUTS
            or len(model["folds"])!=5 or model["offline"] is not True or model["deployed"] is not False):
        raise ValueError("Unknown R13 model")
    original=state["expected"]
    arms=options(state["scores"],[v[134] for v in state["rows"]],original)
    predictions=[]
    for i in sorted(set(arms.values())):
        x=vector(state,i)
        def estimate(weights):
            if (list(x)!=model["keys"] or len(weights)!=len(x)
                    or any(len(w)!=3 or not all(map(number,w)) for w in weights)):
                raise ValueError("Bad swap model")
            return [sum(v*w[j] for v,w in zip(x.values(),weights)) for j in range(3)]
        main,entry,clear=estimate(model["weights"])
        estimates=[estimate(w) for w in model["folds"]]
        mean=sum(v[2] for v in estimates)/5
        se=sqrt(.8*sum((v[2]-mean)**2 for v in estimates))
        # Loss of a main clear or entry is a veto, never a compensating bonus.
        supported=(clear>max(RULE["minGain"],2*se) and min(y[2] for y in estimates)>0
                   and min(main,entry)>=-RULE["maxDrop"] and model["beneficialSeeds"]>=3)
        predictions.append(dict(index=i,main=main,entry=entry,clear=clear,se=se,supported=supported))
    chosen=max((p for p in predictions if p["supported"]),key=lambda p:p["clear"],default=None)
    return dict(step=state["step"],round=13,count=state["count"],expected=original,
                alternative=original if chosen is None else chosen["index"],estimates=predictions)


def advise(model,state,*,own,remaining,reserve,sale_free,no_core_loss,observation):
    if own is not True or not all(number(d) and d>0 for d in (remaining,reserve)):
        return "stop"
    if remaining<=reserve or sale_free is not True or no_core_loss is not True:
        return "hold"
    if action_veto(KINDS.index("field"),observation,slack=remaining-reserve) or observation.identity_verified is not True:
        return "hold"
    picked=choose(model,state)
    if picked is None or picked["expected"]==picked["alternative"]:
        return "hold"
    return "review"
