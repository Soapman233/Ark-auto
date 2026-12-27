"""Offline split policy. Both interventions for a seed stay in the same fold.

At the first actionable opportunity of each type, accept that arm for the
remainder of the match or pass on that type permanently. A rejected type
never blocks the other arm. No score combines two counterfactual futures.
"""
from math import isfinite

import ark_branch_audit as audit
from ark_branch_rank import ABYSS, THRESHOLD, fit, require, score, utility

ARMS = ("buy", "offer")


def examples(pairs, feature):
    """Check complete paired runs, then build a stream containing only pre-action signals."""
    require(len(pairs) > 1 and len({p["seed"] for p in pairs}) == len(pairs)
            and len({p["style"] for p in pairs}) == len(pairs), "repeated starting seed or style")
    rows = []
    for p in pairs:
        row = dict(seed=p["seed"], style=p["style"], opportunities={}, targets={})
        base = utility(p["base"], ABYSS)
        for arm in ARMS:
            decision = audit.audit_pair(p, ABYSS, branch=arm)["decision"]
            x = audit.paired_input(p, ABYSS, feature, branch=arm)
            target = utility(p["guided"][arm], ABYSS) - base
            require((decision is None) == (x is None), "missing branch opportunity")
            if x is None:
                require(target == 0, "different reward without intervention")
            else:
                row["opportunities"][arm] = (decision, x)
                row["targets"][arm] = target
        rows.append(row)
    return rows


def fit_split(rows):
    return {arm: fit([(r["opportunities"][arm][1], r["targets"][arm])
                      for r in rows if arm in r["opportunities"]]) for arm in ARMS}


def choose(models, opportunities):
    """Return immediately on commitment. Never inspect the later candidate's features."""
    require(set(models) == set(ARMS) and set(opportunities) <= set(ARMS), "unexpected policy")
    seen = set()
    for index, _ in opportunities.values():
        require(type(index) is int and index > 0 and index not in seen, "invalid common decision order")
        seen.add(index)
    scores = {}
    for arm in sorted(opportunities, key=lambda a: opportunities[a][0]):
        model = models[arm]
        require(model is None or model["threshold"] == THRESHOLD, "predeclared threshold changed")
        value = score(model, opportunities[arm][1])
        require(value is None or isfinite(value), "invalid prediction")
        scores[arm] = value
        if value is not None and value > THRESHOLD:
            return dict(choice=arm, scores=scores)
    return dict(choice="base", scores=scores)


def predict(rows, models):
    return [dict(seed=r["seed"], style=r["style"], **choose(models, r["opportunities"])) for r in rows]


def cross_validate(rows):
    require(len(rows) > 1 and len({r["seed"] for r in rows}) == len(rows)
            and len({r["style"] for r in rows}) == len(rows), "repeated starting seed or style")
    return [predict([row], fit_split(rows[:i] + rows[i+1:]))[0] for i, row in enumerate(rows)]


def summarize(pairs, predictions):
    require(len(pairs) == len(predictions) > 0, "incomplete evaluation")
    selected = []
    for p, pred in zip(pairs, predictions, strict=True):
        require((p["seed"], p["style"]) == (pred["seed"], pred["style"]), "opening changed")
        key = pred["choice"]
        require(key in (*ARMS, "base"), "unexpected policy")
        selected.append(p["base"] if key == "base" else p["guided"][key])

    def total(games):
        result = {key: sum(g[key] for g in games) for key in
                  ("win","hiddenReached","hidden","alive","lpLost","formed","leaks","passed")}
        result.update(n=len(games), formedWin=sum(g["formed"] and g["win"] for g in games),
                      utility=sum(utility(g, ABYSS) for g in games), reverseProfit=None,
                      changes={a:sum(e["adopted"] and e["proposal"] == a for g in games
                                     for e in g["events"]) for a in ARMS})
        return result

    changes = {}
    for key in ("win","hiddenReached","hidden","alive","formed"):
        for label, before in (("gains", False), ("losses", True)):
            changes.setdefault(key, {})[label] = [
                p["style"] for p,g in zip(pairs, selected, strict=True)
                if p["base"][key] == before and g[key] != before]
    return dict(base=total([p["base"] for p in pairs]), model=total(selected), changes=changes,
                **{a:total([p["guided"][a] for p in pairs]) for a in ARMS})
