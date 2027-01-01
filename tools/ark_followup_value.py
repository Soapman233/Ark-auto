"""Learn the value and downstream cost of two alternatives to one proposed sale.

All targets come from verified, simulator-only branches of the same openings.
An arm selected here never grants permission to send an input to a game.
"""
from argparse import ArgumentParser
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_branch import save
from alpha040_lineups import digest, read, require
from alpha040_rollout import COHORTS
import ark_followup_labels as labels
import ark_hold_value as prior
from ark_pair_audit import match
from ark_policy import REWARDS, number
from ark_policy_fit import reward

ARMS = ("once", "pivot")
OUTPUTS = ("return", "main", "entry", "hidden", "fieldedUpgrades", "lostTransfer", "fieldedSource")
RULE = dict(minVotes=4, minReturn=0., maxMissingUpgrades=.20, maxLostTransfers=.15,
            rejectMerge=True, penalty=4.)


def target(arm, data, label):
    """The immediate transfer is a post-action target, never an input."""
    require(arm in ARMS and data["blocked"] > 0 and not data["failedOverrides"]
            and not data["overflowSwitch"] and not data["blockedPendingEnd"], "Invalid intervention")
    base, candidate = [label["arms"][a] for a in ("observe", arm)]
    left, right = base["outcome"], candidate["outcome"]
    x, y = base["targets"], candidate["targets"]
    for t in (x,y):
        require(type(t["uidFieldedEnd"]) is bool and type(t["sameRoundFieldedUpgrades"]) is int
                and t["sameRoundFieldedUpgrades"] >= 0, "Unknown fielding label")
        if label["reference"] is None:
            require(t["followupUpgrade"] is None, "Unknown reference transfer")
        else:
            require(type(t["followupUpgrade"]) is bool, "Incomplete transfer labels")
    return [reward(right)-reward(left), *(float(right[k]-left[k]) for k in ("win","hid","hcl")),
            float(y["sameRoundFieldedUpgrades"]-x["sameRoundFieldedUpgrades"]),
            float(x["followupUpgrade"] is True and y["followupUpgrade"] is False),
            float(y["uidFieldedEnd"]-x["uidFieldedEnd"])]


def pairs(report, follow):
    for rows in (report,follow):
        require(rows["plan"]==prior.TRIAL and rows["trainingOnly"] is True and rows["onPolicy"] is False
                and rows["deviceInputs"]==0 and not rows["verifiedLive"] and not rows["deployed"]
                and len(rows["rows"])==74, "Expected the frozen training games")
    require(follow["targetOnly"] is True, "Expected labels")
    seen = set()
    for row, label in zip(report["rows"],follow["rows"],strict=True):
        arms = row["arms"]
        base = arms["observe"]
        match([row["seed"],row["cohort"],base["first"]], [label["seed"],label["cohort"],label["first"]],
              "Mismatched training unit")
        require(row["seed"] not in seen and row["cohort"] in COHORTS, "Repeated or unknown opening")
        seen.add(row["seed"])
        s = base["context"]
        for arm in ("observe", *ARMS):
            match(arms[arm]["outcome"], label["arms"][arm]["outcome"], "Changed branch outcome")
            match(s, arms[arm]["context"], "Different initial state")
        require(bool(arms["pivot"]["blocked"]) == prior.eligible(s), "Unexpected release")
        for arm in ARMS:
            if arm=="once" or prior.eligible(s):
                yield arm, row["cohort"], prior.vector(s), target(arm, arms[arm], label)


def fit_arm(samples):
    import numpy as np
    groups, x, y = [np.asarray(v) for v in zip(*samples)]
    require(set(groups)==set(COHORTS) and np.isfinite(x).all() and np.isfinite(y).all(), "Bad samples")
    penalty = np.eye(x.shape[1])*RULE["penalty"]
    penalty[0,0] = 0.
    def solve(a,b):
        return np.linalg.solve(a.T @ a + penalty, a.T @ b)
    predictions, means = np.empty_like(y), np.empty_like(y)
    folds = []
    for cohort in COHORTS:
        held = groups==cohort
        w = solve(x[~held], y[~held])
        predictions[held] = x[held] @ w
        means[held] = y[~held].mean(axis=0)
        folds.append(w.tolist())
    def mse(v):
        return dict(zip(OUTPUTS, ((y-v)**2).mean(axis=0).tolist()))
    return dict(samples=len(samples), informative=int((y[:,0]!=0).sum()), weights=solve(x,y).tolist(),
                folds=folds, heldMSE=mse(predictions), meanMSE=mse(means))


def train(report, trial):
    require(digest(report)==prior.TRAIN, "Training archive changed")
    rows = list(pairs(read(report),labels.summarize(trial)))
    return dict(version=1, training=prior.TRAIN, plan=prior.TRIAL, labeler=digest(Path(labels.__file__)),
                rewards=list(REWARDS), outputs=list(OUTPUTS), rule=RULE, offline=True, deployed=False,
                arms={a:fit_arm([s for k,*s in rows if k==a]) for a in ARMS})


def choose(model, state):
    """Use predictions of opportunity cost as vetoes, never as wins."""
    require(model["version"]==1 and model["training"]==prior.TRAIN and model["plan"]==prior.TRIAL
            and model["outputs"]==list(OUTPUTS) and model["rewards"]==list(REWARDS)
            and model["offline"] is True and model["deployed"] is False, "Wrong decision model")
    match(model["rule"], RULE, "Changed rule")
    if state is None:
        return dict(arm="observe", reason="no-sale")
    x = prior.vector(state)
    if state["pending"] or state["overflow"] or state["life"]<=4:
        return dict(arm="observe", reason="unsafe")
    if state["possibleMerge"]:
        return dict(arm="observe", reason="merge")
    def score(weights):
        require(len(weights)==len(x) and all(len(v)==len(OUTPUTS) and all(map(number,v))
                for v in weights), "Invalid weights")
        return {k:sum(a*b[i] for a,b in zip(x,weights)) for i,k in enumerate(OUTPUTS)}
    selected, gain, estimates = "observe", RULE["minReturn"], {}
    for arm in ARMS:
        if arm=="pivot" and not prior.eligible(state):
            continue
        net = model["arms"][arm]
        require(len(net["folds"])==len(COHORTS), "Missing cohort")
        y = score(net["weights"])
        votes = sum(score(w)["return"]>0 for w in net["folds"])
        veto = (y["fieldedUpgrades"] < -RULE["maxMissingUpgrades"]
                or y["lostTransfer"]>RULE["maxLostTransfers"])
        estimates[arm] = dict(y, votes=votes, costVeto=veto)
        if (not veto and votes>=RULE["minVotes"] and y["main"]>=0 and y["hidden"]>0
                and y["return"]>gain):
            selected, gain = arm, y["return"]
    return dict(arm=selected, reason="keep-policy" if selected=="observe" else selected, estimates=estimates)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("report","trial","output"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    require(not args.output.exists(), "Existing output")
    model = train(args.report, args.trial)
    save(args.output, model)
    print(digest(args.output))
    for name,arm in model["arms"].items():
        print(name,arm["samples"],arm["informative"],arm["heldMSE"],arm["meanMSE"])
