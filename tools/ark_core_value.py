"""Fit a last-core outcome model and compare it with a constant on omitted games.

Labels come from the fixed training cohort only. Both treatments of an opening
leave the fit together. The second and third outputs describe subsequent sales
of the same name, not verified removal, ownership or permission to sell.
"""
from argparse import ArgumentParser
from collections import defaultdict, Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_branch import save
from alpha040_lineups import read, digest, require, styles
import ark_core_pairs
from ark_policy_fit import reward
from ark_policy import KINDS, REWARDS, number

TARGETS = ("returnDelta", "soldAgainThisRound", "soldAgainAnyRound")
PENALTY = 2.


def features(state, actions, gap, names):
    """Inputs are visible before the proposed action. Same encoding for either comparison arm."""
    rnd, funds, hp, room = (state[k] for k in ("round", "gold", "life", "room"))
    require(type(rnd) is int and 1 <= rnd <= 14 and number(funds) and funds >= 0
            and type(hp) is int and hp > 0 and type(room) is int and 0 <= room <= 10
            and type(state["zone"]) is int and state["zone"] in (1,2,3)
            and type(state["elite"]) is bool and len(set(names)) == 4 and state["core"] in names
            and len(actions) == 2 and all(type(k) is int and 0 <= k < len(KINDS) for k in actions)
            and actions[0] == 2 and actions[1] != 2 and number(gap) and gap >= 0, "Invalid last-copy pair")
    return [1., rnd/14, min(funds/20, 1.), hp/40, room/10, float(state["elite"]), gap/(1+gap),
            *(float(state["zone"] == k) for k in (1,2,3)),
            *(float(state["core"] == name) for name in names),
            *(float(actions[1] == k) for k in range(len(KINDS)) if k != 2)]


def targets(row):
    rnd, later = row["state"]["round"], row["laterSaleOfSameName"]
    require(all(type(i) is int and rnd <= i <= 15 for i in later)
            and later == sorted(later) and row["pairedOutcomeOnly"] is True and row["onPolicy"] is False,
            "Unexpected target")
    return [reward(row["after"])-reward(row["before"]), float(rnd in later), float(bool(later))]


def fit(rows, names):
    import numpy as np
    by_game = defaultdict(list)
    for r in rows:
        by_game[r["seed"]].append(r)
    require(len(by_game) >= 3, "Insufficient games")
    design, outcomes, seeds, weights = [], [], [], []
    for seed, group in by_game.items():
        require(sorted(r["tag"] for r in group) in (["nonSale"], ["end","nonSale"])
                and len({r["view"] for r in group})==1, "Duplicate or different decision")
        for r in group:
            design.append(features(r["state"], r["actions"], r["gap"], names))
            outcomes.append(targets(r))
            seeds.append(seed)
            weights.append(1/len(group))
    x, y, w = np.array(design), np.array(outcomes), np.array(weights)[:, None]
    penalty = PENALTY * np.eye(x.shape[1])
    penalty[0,0] = 0.

    def solve(tr):
        return np.linalg.solve(x[tr].T @ (w[tr] * x[tr]) + penalty, x[tr].T @ (w[tr] * y[tr]))

    pred, mean = np.empty_like(y), np.empty_like(y)
    for seed in by_game:
        test = np.asarray(seeds) == seed
        pred[test] = x[test] @ solve(~test)
        mean[test] = (w[~test]*y[~test]).sum(0)/w[~test].sum()
    pred[:, 0] = pred[:, 0].clip(-1, 1)
    pred[:, 1:] = pred[:, 1:].clip(0, 1)

    def loss(a):
        return dict(zip(TARGETS, ((w*(a-y)**2).sum(0)/w.sum()).tolist()))
    stats = {}
    for kind in ("nonSale", "end"):
        subset = [r for r in rows if r["tag"] == kind]
        stats[kind] = dict(pairs=len(subset), byAction=dict(Counter(r["changed"]["kind"] for r in subset)),
                           sameRound=sum(targets(r)[1] for r in subset),
                           anyRound=sum(targets(r)[2] for r in subset),
                           gains=sum(targets(r)[0] > 0 for r in subset),
                           losses=sum(targets(r)[0] < 0 for r in subset))
    return dict(version=1, games=len(by_game), comparisons=len(rows), targets=TARGETS,
                core=names, rewards=REWARDS, coef=solve(slice(None)).tolist(), ridge=PENALTY,
                diagnostics=dict(leaveOneGameOutMSE=loss(pred), trainingMeanMSE=loss(mean), groups=stats),
                offline=True, deployed=False, verifiedLive=False, deviceInputs=0, authorized=False)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("branches", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    folder = args.branches.resolve()
    path = folder / "labels.json"
    pin = digest(path)
    ark_core_pairs.run(args.source.resolve(), folder, 2, verify=True)
    rows = read(path)
    require(digest(path) == pin, "Labels changed during audit")
    result = fit(rows, styles()["court"]["core"])
    save(args.output, dict(result, labels=pin))
    print(result["diagnostics"])
