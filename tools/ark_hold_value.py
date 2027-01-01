"""Estimate the incremental value of a conditional last-core hold in offline simulation.

The only comparison here is Pivot versus the original proposal. One-step and
unconditional holds remain diagnostics. The model confers no permission to sell.
"""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_branch import save
from alpha040_lineups import digest, read, require
from alpha040_rollout import COHORTS
from ark_hold_audit import policy
from ark_policy import REWARDS, number
from ark_policy_fit import reward

TRAIN = "2ac54cedf3b9f9ff6b46c5099b6f34cf57e99283d5586249faf9a8ab3960791a"
TRIAL = "983caf5614fc3d2da5d6c1e79d054ce9d887a41f662d7ae3174a74824c11bd3a"
RIDGE = 2.0
OUTPUTS = ["returnDelta","mainDelta","entryDelta","hiddenDelta","firstRoundUid","fieldedAt14"]
RULE = dict(minPositiveFolds=4, rejectPossibleMerge=True, minEffect=0.0)


def eligible(state):
    return policy("pivot", eligible=True, first=True, target=True, released=False,
                  offers=int(state["pending"]), overflow=state["overflow"], room=state["room"],
                  life=state["life"], rnd=state["rnd"], partner=state["partner"])=="protect"


def vector(s):
    """The first raw decision only. Never include seed, teammate roster or post-action information."""
    for name in ("partner","elite","equipped","pending","overflow","possibleMerge","deployed"):
        require(type(s[name]) is bool, "Unknown context flag")
    for name in ("room","life","quote","opportunity","alternative","core","rnd","zone"):
        require(type(s[name]) is int and s[name]>=0, "Unknown economic state")
    require(1<=s["rnd"]<=14 and 1<=s["core"]<=4 and 1<=s["zone"]<=3 and s["room"]<=10
            and s["life"]>0 and s["alternative"] in (0,1,3,4,5,6,7,8)
            and s["deployed"]==(s["zone"]==1)
            and number(s["gap"]) and number(s["gold"]) and min(s["gap"],s["gold"])>=0,
            "Invalid sale decision")
    return [1., s["rnd"]/14, min(1.,s["gold"]/20), s["life"]/40, s["room"]/10, s["quote"]/6,
            float(s["deployed"]), float(s["partner"]), float(s["elite"]), float(s["equipped"]),
            min(1.,s["opportunity"]/5), float(s["possibleMerge"]), s["gap"]/(1+s["gap"]),
            *(float(s["core"]==v) for v in range(1,5)),
            *(float(s["alternative"]==v) for v in (0,1,3,4,5,6,7,8))]


def label(arms):
    base, test = arms["observe"], arms["pivot"]
    a, b = base["outcome"], test["outcome"]
    require(test["blocked"]>0 and base["context"]==test["context"] and not test["failedOverrides"]
            and not test["blockedPendingEnd"] and not test["overflowSwitch"], "Invalid comparison")
    return [reward(b)-reward(a), *(float(b[k]-a[k]) for k in ("win","hid","hcl")),
            float(test["atEnd"]), float(bool(test["r14"] and test["r14"]["fielded"]))]


def diagnostics(np, x, y, groups):
    """Fit all outputs from the same cohort splits. Each opening contributes once."""
    require(set(groups)==set(COHORTS), "Need all training rosters")
    x, y = np.array(x), np.array(y)
    pred, mean = np.empty_like(y), np.empty_like(y)
    penalty = np.eye(x.shape[1])*RIDGE
    penalty[0,0] = 0.
    def solve(a,b):
        return np.linalg.solve(a.T @ a + penalty, a.T @ b)
    folds = []
    for k in COHORTS:
        mask = np.array(groups)==k
        weights = solve(x[~mask],y[~mask])
        pred[mask] = x[mask] @ weights
        mean[mask] = y[~mask].mean(axis=0)
        folds.append(weights.tolist())
    def mse(p):
        return dict(zip(OUTPUTS, ((y-p)**2).mean(axis=0).tolist()))
    return dict(coef=solve(x,y).tolist(), folds=folds, oofMSE=mse(pred), meanMSE=mse(mean))


def fit(data):
    import numpy as np
    require(data["plan"]==TRIAL and data["trainingOnly"] is True and data["onPolicy"] is False
            and data["deviceInputs"]==0 and not data["verifiedLive"] and not data["deployed"],
            "Wrong experiment")
    rows = data["rows"]
    require(len(rows)==len({r["seed"] for r in rows})==74, "Missing training games")
    x, y, groups = [], [], []
    for r in rows:
        arms = r["arms"]
        state = arms["observe"]["context"]
        require(eligible(state)==bool(arms["pivot"]["blocked"]), "Eligibility drift")
        if not eligible(state):
            continue
        x.append(vector(state))
        y.append(label(arms))
        groups.append(r["cohort"])
    return dict(version=1, training=TRAIN, rows=len(x), informative=sum(v[0]!=0 for v in y),
                groups=dict(Counter(groups)), rewards=list(REWARDS), objectives=OUTPUTS, rule=RULE,
                offline=True, verifiedLive=False, ridge=RIDGE, deviceInputs=0, authorized=False,
                deployed=False, **diagnostics(np,x,y,groups))


def choose(model, state):
    """Simulated strategy selection only. Observe leaves the rollout unmodified."""
    require(model["version"]==1 and model["training"]==TRAIN and model["rule"]==RULE
            and model["objectives"]==OUTPUTS and len(model["folds"])==len(COHORTS), "Wrong model")
    x = vector(state)
    if not eligible(state):
        return dict(arm="observe", reason="outside")
    def estimate(weights):
        require(len(weights)==len(x) and all(len(v)==len(OUTPUTS) and all(map(number,v))
                for v in weights), "Invalid weights")
        return sum(v[0]*f for v,f in zip(weights,x))
    effect = estimate(model["coef"])
    votes = sum(estimate(w)>0 for w in model["folds"])
    reason = ("merge" if state["possibleMerge"] else "nonpositive" if effect<=RULE["minEffect"]
              else "unstable" if votes<RULE["minPositiveFolds"] else "supported")
    return dict(arm="pivot" if reason=="supported" else "observe", reason=reason, effect=effect,
                positiveFolds=votes)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("report", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    require(digest(args.report)==TRAIN, "Unknown training archive")
    model = fit(read(args.report))
    save(args.output, model)
    print(digest(args.output), model["rows"], model["informative"], model["oofMSE"], model["meanMSE"])
