"""Offline policy choice from paired multi-round simulations only.

One target per starting seed. At the first common eligible decision, estimate
the value of switching policies through settlement. Later choices have no
independent counterfactual and therefore never receive individual win labels.
"""
from copy import deepcopy
from math import isfinite

STANDARD = "mode_multi_funny"
ABYSS = "mode_multi_abyss"
PRE = ("round", "proposal", "action", "original", "name", "boss", "fixture")
THRESHOLD = .05


def require(value, message):
    if not value:
        raise ValueError(message)


def utility(arm, mode):
    require(mode in (STANDARD, ABYSS), "unregistered mode")
    require(all(type(arm[k]) is bool for k in ("win", "alive", "formed")), "invalid outcome")
    require(type(arm["hidden"]) is bool if mode == ABYSS else arm["hidden"] is None, "hidden label")
    last = 15 if mode == ABYSS else 14
    require(type(arm["passed"]) is int and 0 <= arm["passed"] <= last, "invalid round count")
    return (float(arm["win"]) + .5 * bool(arm["hidden"]) + .25 * arm["alive"]
            + .125 * (arm["formed"] and arm["win"]) + .125 * arm["passed"] / last)


def _check_events(arm, alternative, mode):
    first = None
    previous = (0, 0)
    closed = set()
    for e in arm["events"]:
        r, decision = e["round"], e["decision"]
        require(type(r) is int and type(decision) is int and r > 0 and r >= previous[0]
                and decision > previous[1] and r not in closed, "decision order")
        previous = r, decision
        kind = e["proposal"]
        require(kind in ("buy", "offer") and e["action"]["kind"] == kind
                and e["original"] != e["action"] and type(e["boss"]) is bool, "proposal")
        state = e["fixture"]["state"]
        require(state["config"]["modeId"] == mode and state["self"]["bandId"] == "band_bonus"
                and state["match"]["round"] == r, "state identity")
        minimum = (26 if e["boss"] else 12) + (12.1 if kind == "buy" else 27)
        seconds = e["fixture"]["left"]
        require(type(seconds) in (int, float) and isfinite(seconds) and seconds >= 0, "clock")
        eligible = seconds >= minimum
        take = alternative and eligible
        require(e["eligible"] is eligible and e["adopted"] is take and e["required"] == minimum, "time gate")
        if eligible:
            closed.add(r)
            if first is None:
                first = e
        chosen = e["action"] if take else e["original"]
        receipt = e["receipt"]
        require(receipt["action"] == e["selected"] == chosen and receipt["round"] == r
                and receipt["decision"] == decision and receipt["fundsBefore"] == state["self"]["funds"]
                and receipt["fundsAfter"] - receipt["fundsBefore"] == receipt["delta"], "wrong receipt")
        if chosen["kind"] != "end":
            require(receipt["source"] == "C.apply" and receipt["ok"] is True, "command failed")
        if chosen["kind"] in ("buy","offer"):
            shop = state["self"]["shop"]
            if chosen["kind"] == "offer":
                shop = shop["rewardOffer"]
            index = chosen["idx"]
            require(type(index) is int and 0 <= index < len(shop["slots"]), "wrong slot")
            item = shop["slots"][index]
            slot = receipt["slot"]
            require(item and slot and item["id"] == slot["id"] and item["price"] == slot["price"]
                    and not item.get("sold") and slot["soldBefore"] is False, "changed card")
    return first


def paired_input(pair, mode, features):
    """Return a single pre-action input, or None for a no-op pair."""
    require(pair["mode"] == mode and pair["band"] == "band_bonus" and pair["replayOk"] is True
            and pair["base"] == pair["replay"], "unreproducible baseline")
    base, guided = pair["base"], pair["guided"]
    a = _check_events(base, False, mode)
    b = _check_events(guided, True, mode)
    if a is None or b is None:
        require(a is b and base == guided, "unpaired branch")
        return None
    require(a["decision"] == b["decision"] and all(a[k] == b[k] for k in PRE), "divergent first inputs")
    # Explicit projection denies the extractor access to receipts, behavior,
    # all later events and terminal scores, including those of the other arm.
    data = features(pair["style"], {k:deepcopy(a[k]) for k in PRE})
    require(data and all(type(x) in (int, float) and isfinite(x) for x in data.values()), "bad features")
    return data


def fit(rows):
    """Fold-local ridge. A flat zero target must not produce deployment weights."""
    import numpy as np

    eligible = [(x,y) for x,y in rows if x is not None]
    if not eligible or not any(y for _,y in eligible):
        return None
    names = sorted(eligible[0][0])
    require(all(sorted(x) == names for x,_ in eligible), "feature schema mismatch")
    values = np.array([[x[k] for k in names] for x,_ in eligible], dtype=np.float64)
    target = np.array([y for _,y in eligible],dtype=np.float64)
    require(np.isfinite(values).all() and np.isfinite(target).all(), "non-finite training data")
    keep = np.ptp(values,axis=0) > 0
    values = values[:,keep]
    mean, scale = values.mean(axis=0), np.maximum(1.,values.std(axis=0))
    design = np.column_stack((np.ones(len(target)), np.clip((values-mean)/scale, -3., 3.)))
    w = np.linalg.solve(design.T @ design + 5.*np.eye(design.shape[1]), design.T @ target)
    return dict(keys=[key for key,ok in zip(names,keep) if ok],mean=mean.tolist(),scale=scale.tolist(),
                weights=w.tolist(),threshold=THRESHOLD)


def score(model, x):
    if model is None or x is None:
        return None
    total = model["weights"][0]
    for k,m,s,w in zip(model["keys"],model["mean"],model["scale"],model["weights"][1:],strict=True):
        require(isfinite(x[k]) and s >= 1, "invalid feature or scale")
        total += min(3.,max(-3.,(x[k]-m)/s))*w
    return total


def evaluate(pairs, mode, features):
    require(len(pairs) > 1 and len({p["seed"] for p in pairs}) == len(pairs)
            and len({p["style"] for p in pairs}) == len(pairs), "expected distinct paired seeds and styles")
    rows = [(paired_input(p,mode,features),utility(p["guided"],mode)-utility(p["base"],mode)) for p in pairs]
    predictions = []
    for i,(x,y) in enumerate(rows):
        s = score(fit(rows[:i]+rows[i+1:]),x)
        predictions.append(dict(style=pairs[i]["style"],seed=pairs[i]["seed"],eligible=x is not None,
                                value=s,adopted=s is not None and s > THRESHOLD,actualDifference=y))
    return predictions, fit(rows)
