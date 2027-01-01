"""Conditional trade value after a proposed sale. Offline review only.

One opening carries one unit of total weight, including when six different
purchases are available. Predict team outcomes and deployment cost separately.
No post-sale observation is a model input or permission to sell.
"""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from alpha040_branch import save
from alpha040_lineups import digest, read, require
from alpha040_rollout import COHORTS
from ark_hold_value import vector
from ark_pair_audit import match
from ark_policy import REWARDS, number, action_veto
from ark_policy_fit import reward
from ark_trade_trial import actions
from ark_trade_expand import FIRST, SIZE
from ark_final_board import CHESS, VOCAB

METRICS = ("win","hid","hcl")
OUTPUTS = ("return","main","entry","hidden","fielded")
RULE = dict(minPositiveFolds=4, minReturn=.01, minFielded=-.1, minWinningOpenings=2, penalty=3.)


PROFESSIONS = ("CASTER","MEDIC","PIONEER","SNIPER","SPECIAL","SUPPORT","TANK","WARRIOR")
CHESS_PIN = "f776c37b16ee541e15f9ea45d10d0101d014e246e00ebf7e0500e516ccafd466"
VOCAB_PIN = "ce87e41ddfaeb39729cf972c4d293b4b73d4248c85b316d6c35b4fade92a0b16"


def role_vector(card):
    """Static attributes available before purchase. Unknown operators get a missing flag."""
    prof, stats = card["profession"], card.get("stats")
    if prof is None:
        return [1.]+[0.]*16
    require(prof in PROFESSIONS and card["position"] in ("MELEE","RANGED")
            and type(card["canHitFly"]) is bool and card["dmgType"] in ("phys","arts","heal"),
            "Unknown role attributes")
    scale = {"blockCnt":3,"maxHp":4000,"atk":1000,"def":800,"res":40}
    require(all(number(stats[k]) for k in scale),"Missing unit stats")
    return [0., *(float(prof==p) for p in PROFESSIONS),float(card["position"]=="MELEE"),
            float(card["canHitFly"]),float(card["dmgType"]=="arts"),*(stats[k]/v for k,v in scale.items())]


def role_book():
    require(digest(CHESS)==CHESS_PIN and digest(VOCAB)==VOCAB_PIN,"Unpinned operator data")
    units = read(CHESS)
    return {str(i):role_vector(units[key]) for i,key in enumerate(read(VOCAB)["chess"],1)}


def features(state, context, roles=None):
    """Score all unlocked targets without observing the next shop action."""
    shared = vector(context)
    match([state["round"],state["zone"],state["room"],state["resale"]],
          [context["rnd"],context["zone"],context["room"],context["quote"]],"Wrong sale")
    require(number(state["gold"]) and state["gold"]==context["gold"],"Wrong gold")
    cards = {b["slot"]:b for b in state["buy"]}
    choices = actions(state)
    result = {}
    for key,act in choices.items():
        if act["kind"]=="field":
            result[key] = ("field",shared+[1.]+[0.]*10)
            continue
        b = cards[act["slot"]]
        require(type(b["price"]) is int and type(b["normals"]) is int and b["normals"]>=0
                and all(type(b[f]) is bool for f in ("instant","elite","needsCash","needsRoom"))
                and b["needsCash"]==(state["gold"]<b["price"])
                and b["needsRoom"]==(state["room"]==0),"Invalid target state")
        family = "merge" if b["instant"] else "copy" if b["normals"] else "first"
        price = b["price"]/5.
        spare = (state["gold"]+state["resale"]-b["price"])/20
        copies = min(2,b["normals"])/2.
        result[key] = (family,shared+[0.,price,spare,copies,float(b["elite"]),float(b["instant"]),
                 float(b["needsCash"]),float(b["needsRoom"]),price*b["needsRoom"],
                 copies*context["rnd"]/14,float(b["instant"] and context["deployed"])])
    if roles is not None:
        for key,act in choices.items():
            code = state["code"] if key=="field" else act["id"]
            z = roles.get(str(code))
            require(isinstance(z,list) and len(z)==17 and all(map(number,z)),"Unknown role vector")
            result[key][1].extend(z)
    return result


def delta(original, arm):
    x,y = original["outcome"],arm["outcome"]
    fields = [r["targets"]["sameRoundFieldedUpgrades"] for r in (original,arm)]
    require(all(type(n) is int and n>=0 for n in fields),"Missing fielding target")
    return [reward(y)-reward(x), *(float(y[k]-x[k]) for k in METRICS),float(fields[1]-fields[0])]


def samples(row,roles=None):
    if not row["arms"]:
        return []
    original = row["observe"]
    if original["layoutFallbacks"] or any(a["layoutFallbacks"] for a in row["arms"].values()):
        return []
    targets = features(row["state"],row["context"],roles)
    offered = actions(row["state"])
    require(targets.keys()==row["arms"].keys(),"Missing intervention")
    rows = []
    for key,(family,x) in targets.items():
        arm = row["arms"][key]
        match(arm["choice"],offered[key],"Wrong purchase target")
        rows.append((row["seed"],row["cohort"],family,x,delta(original,arm),1./len(targets)))
    return rows


def train(reports,roles=None):
    import numpy as np
    data,seen = [],set()
    for report,split,expected in zip(reports,("train","expanded"),(74,SIZE*5),strict=True):
        require(report["split"]==split and report["trainingOnly"] is True and report["offline"] is True
                and report["verifiedLive"] is False and report["deviceInputs"]==0 and not report["deployed"]
                and not report["onPolicy"] and len(report["rows"])==expected,"Wrong training archive")
        for row in report["rows"]:
            s = row["seed"]
            require(type(s) is int and s not in seen and row["cohort"] in COHORTS and
                    (121910000<=s<121910160 if split=="train" else FIRST<=s<FIRST+SIZE*5),
                    "Repeated or nontraining seed")
            seen.add(s)
            data.extend(samples(row,roles))
    seed,group,family,x,y,wt = [np.asarray(v) for v in zip(*data)]
    require(set(group)==set(COHORTS) and np.isfinite(x).all() and np.isfinite(y).all(),"Invalid data")
    require(all(abs(wt[seed==s].sum()-1.)<1e-9 for s in set(seed)),"Unequal opening weights")
    penalty = np.eye(x.shape[1])*RULE["penalty"]
    penalty[0,0] = 0.
    def solve(mask):
        a = x[mask]
        z = a.T*wt[mask]
        return np.linalg.solve(z@a+penalty,z@y[mask]).tolist()
    pred,mean = np.empty_like(y),np.empty_like(y)
    folds = []
    for roster in COHORTS:
        held = group==roster
        coef = solve(~held)
        pred[held] = x[held] @ coef
        mean[held] = np.average(y[~held],weights=wt[~held],axis=0)
        folds.append(coef)
    def mse(v):
        return dict(zip(OUTPUTS,np.average((y-v)**2,weights=wt,axis=0).tolist()))
    def openings(mask):
        return len(set(seed[mask]))
    support = {}
    for k in ("field","merge","copy","first"):
        m = family==k
        support[k] = dict(openings=openings(m),positive=openings(m & (y[:,3]>0)),
                          negative=openings(m & (y[:,3]<0)))
    return dict(version=1,roles=roles,training=[r["plan"] for r in reports],trainingOnly=True,offline=True,
                deployed=False,rule=dict(RULE),rewards=list(REWARDS),outputs=list(OUTPUTS),
                coef=solve(np.ones(len(data),dtype=bool)),folds=folds,mse=mse(pred),meanMSE=mse(mean),
                samples=len(data),openings=len(set(seed)),informative=openings(y[:,0]!=0),support=support)

def rank(model,state,context):
    """Report a raw best target separately from the conservative policy."""
    require(model["trainingOnly"] is True and model["offline"] is True and not model["deployed"]
            and model["version"]==1 and model["outputs"]==list(OUTPUTS)
            and model["rewards"]==list(REWARDS) and len(model["folds"])==len(COHORTS),"Wrong model")
    match(model["rule"],RULE,"Wrong trade policy")
    scores = {}
    def estimate(weights,x):
        require(len(weights)==len(x) and all(len(row)==len(OUTPUTS) and all(map(number,row))
                for row in weights),"Invalid model coefficients")
        return {k:sum(w[i]*v for w,v in zip(weights,x)) for i,k in enumerate(OUTPUTS)}
    if state:
        for key,(family,x) in features(state,context,model.get("roles")).items():
            est = estimate(model["coef"],x)
            votes = sum(estimate(w,x)["return"]>0 for w in model["folds"])
            support = model["support"][family]["positive"]
            require(type(support) is int and support>=0,"Unknown supporting openings")
            accepted = (votes>=RULE["minPositiveFolds"] and support>=RULE["minWinningOpenings"]
                        and est["return"]>RULE["minReturn"] and est["main"]>=0 and est["hidden"]>0
                        and est["fielded"]>=RULE["minFielded"] and not context["overflow"]
                        and not context["pending"] and context["life"]>4)
            scores[key] = dict(est,family=family,votes=votes,positive=support,accepted=accepted)
    def best(keys):
        return max(keys,key=lambda k:scores[k]["return"],default="observe")
    raw = best(scores)
    guarded = best(k for k,v in scores.items() if v["accepted"])
    merge = next((k for k,v in scores.items() if v["family"]=="merge"),"observe")
    return dict(raw=raw,guarded=guarded,merge=merge,scores=scores)


def review(model,state,context,*,own,remaining,reserve,source,target,unresolved):
    """Read-only desktop review. The simulator supplies no OCR or timing evidence.

    A matching last-core observation cannot be cleared for sale here. Even a
    preferred deployment needs its own image and a new native check.
    """
    if own is not True or not all(number(v) and v>0 for v in (remaining,reserve)):
        return dict(decision="stop",reason="turn-or-clock")
    if remaining<=reserve:
        return dict(decision="ready",reason="reserve")
    if unresolved is not False:
        return dict(decision="stop",reason="uncertain-source")
    if not state:
        return dict(decision="defer",reason="no-sale")
    choice = rank(model,state,context)["guarded"]
    kind = 6 if choice=="field" else 2
    slack = remaining-reserve
    veto = action_veto(kind,source,slack=slack)
    if veto:
        return dict(decision="ready" if veto=="deadline" else "recheck",reason=veto)
    if source.identity_verified is not True:
        return dict(decision="recheck",reason="identity")
    if choice=="field":
        veto = action_veto(6,target,slack=slack-source.seconds)
        if veto:
            return dict(decision="ready" if veto=="deadline" else "recheck",reason=veto)
        return dict(decision="review-field",uid=state["uid"])
    # Every target in this experiment is the last copy. A negative flag
    # from another observer conflicts with the simulator's trusted prefix.
    return dict(decision="recheck",reason="core-disagreement")


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("initial","expanded","output"):
        cli.add_argument(name,type=Path)
    cli.add_argument("--pins",nargs=2,required=True)
    cli.add_argument("--roles",action="store_true",help="Add fixed unit attributes to the economic features")
    opt = cli.parse_args()
    inputs = (opt.initial,opt.expanded)
    require(not opt.output.exists() and [digest(p) for p in inputs]==opt.pins,"Wrong training inputs")
    model = train([read(p) for p in inputs],role_book() if opt.roles else None)
    save(opt.output,dict(model,reports=opt.pins,algorithm=digest(Path(__file__))))
    print(digest(opt.output))
    print({k:v for k,v in model.items() if k not in ("coef","folds","roles")})
