"""Offline second-decision policy. Never infer that a new screen or debit is verified."""
from math import fsum, isfinite
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_equal_features as features
import ark_equal_policy as policy
import ark_equal_risk as risk
from ark_move_policy import _fit, probabilities
from ark_second_collect import ACTIONS, decision, first, guard, offer, require, FLAGS

INPUTS = (*features.INPUTS, "freeNow", "fee", "moneyAfterRebuy", "refreshGap", "endGap",
          "coreOffered", "mergeOffered", "oldGrantsOnSale", "newGrantsOnSale")
RULES = dict(minSupport=3, voteFraction=.75, main=.25, last=.10, ridge=16., confidence=.95,
             charges="buy + full scan + optional refresh + full scan + ready")
VERSION = "ark-second-1"


def observe(folder, task):
    """Bind the next ranked action to a fresh inventory. No future steps or rewards."""
    q, p = task["first"], task["second"]
    inputs = offer._inputs(folder, p["step"])
    guard.audit.match(decision(q, inputs), p, "Changed buyback observation")
    ti, tf, kinds, ptr, codes, scores, _, _ = inputs
    old, new = q["original"], q["changed"]
    require(all(map(isfinite, (v for row in tf for v in row))), "Nonfinite state")
    g = tf[0]
    free = offer._amount(g[5], 3)
    cores = {k for pair in guard.point.families() for k in pair}
    ops = [j for j, kind in enumerate(kinds) if kind == offer.BUY and codes[j]]
    require(all(0 < ptr[j][0] < len(ti) and ti[ptr[j][0]][:2] == (2, codes[j]) for j in ops),
            "Damaged offer pointers")
    core = any(codes[j] in cores for j in ops)
    merge = any(tf[ptr[j][0]][10] for j in ops)
    cards = features._cards()[0]
    def grant(card):
        return "garrison_200_a" in cards[card["code"]]["garrisonIds"]
    x = features.features(folder, q)
    best = scores[p["expected"]]
    x.extend(map(float, (free, free == 0, p["gold"]-q["price"], best-scores[p["choices"]["refresh"]],
                         best-scores[p["choices"]["end"]], core, merge, grant(old), grant(new))))
    return dict(x=x, free=free, overflow=first.overflow_count(ti),
                unsettled=any(g[i] for i in (17, 24, 26, 30, 31)), core=core, merge=merge,
                full=x[INPUTS.index("deployed")] == x[INPUTS.index("capacity")] > 0)


def valid(x):
    return type(x) is list and len(x) == len(INPUTS) and all(
        type(v) in (int, float) and isfinite(v) for v in x)


def training(rows, exclude, action):
    require(action in ACTIONS and set(exclude) <= set(policy.GROUPS) and len(exclude) <= 2,
            "Unknown split or action")
    seen, included, samples = set(), set(), []
    for row in rows:
        seed, group = row["seed"], row["cohort"]
        require(type(seed) is int and seed not in seen and group in policy.GROUPS, "Duplicate or unknown opening")
        seen.add(seed)
        if group in exclude:
            continue
        effect = row["effects"][action]
        require(valid(row["x"]) and all(type(effect[k]) is int and abs(effect[k]) <= 1 for k in ("main", "hidden"))
                and type(effect["last"]) is int, "Invalid second-action target")
        included.add(group)
        samples.append((group, row["x"], effect))
    require(included == set(policy.GROUPS)-set(exclude), "Missing team")
    return samples


def fit(rows, exclude, action):
    import numpy as np
    samples = training(rows, exclude, action)
    targets = [t["hidden"] for _, _, t in samples]
    support = min(targets.count(1), targets.count(-1))
    model = dict(exclude=sorted(exclude), action=action, support=support, size=len(samples))
    if support < RULES["minSupport"]:
        return dict(model, net=None)
    net = _fit([(g, [(x, d["hidden"])]) for g, x, d in samples])
    z = np.asarray([x for _, x, _ in samples], dtype=float)
    z = np.column_stack([np.ones(len(z)), np.clip((z-net["means"])*net["scale"], -3., 3.)])
    y = np.asarray([[d["main"], d["last"]] for _, _, d in samples], dtype=float)
    reg = np.diag([0.] + [RULES["ridge"]]*len(INPUTS))
    return dict(model, net=net, aux=np.linalg.solve(z.T@z+reg, z.T@y).T.tolist())


def ensemble(rows, held=None):
    require(held is None or held in policy.GROUPS, "Unknown team")
    drop = [] if held is None else [held]
    heads = {k: dict(full=fit(rows, drop, k), votes={g: fit(rows, [*drop, g], k)
                  for g in policy.GROUPS if g != held}) for k in ACTIONS}
    return dict(**FLAGS, version=VERSION, inputs=list(INPUTS), rules=RULES.copy(), held=held, heads=heads)


def _predict(model, x, action, exclude):
    require(model["exclude"] == sorted(exclude) and model["action"] == action, "Cross-team leak")
    if model["net"] is None or model["support"] < RULES["minSupport"]:
        return None
    net = model["net"]
    require(model["size"] == net["games"] and min(net["gains"], net["losses"]) == model["support"],
            "Inconsistent support")
    gain, loss = probabilities(net, x)
    z = [1.] + [min(3., max(-3., (a-m)*s)) for a, m, s in zip(x, net["means"], net["scale"], strict=True)]
    main, last = (fsum(a*b for a, b in zip(z, w, strict=True)) for w in model["aux"])
    require(all(map(isfinite, (gain, loss, main, last))), "Nonfinite predictions")
    value = gain-loss-RULES["main"]*max(0., -main)-RULES["last"]*max(0., last)
    return dict(gain=gain, loss=loss, main=main, last=last, value=value)


def predict(model, x):
    held = model["held"]
    require(valid(x) and model["inputs"] == list(INPUTS) and model["rules"] == RULES
            and model["version"] == VERSION and set(model["heads"]) == set(ACTIONS)
            and (held is None or held in policy.GROUPS)
            and all(model[k] is v for k, v in FLAGS.items()), "Wrong policy")
    drop = [] if held is None else [held]
    out = {}
    for k, head in model["heads"].items():
        require(set(head["votes"]) == set(policy.GROUPS)-set(drop), "Missing votes")
        pred = _predict(head["full"], x, k, drop)
        votes = [_predict(m, x, k, [*drop, g]) for g, m in head["votes"].items()]
        if pred is not None:
            out[k] = dict(pred, supported=all(v is not None for v in votes) and
                          sum(v["value"] > 0 for v in votes) >= RULES["voteFraction"]*len(votes))
    return out


def compare(q, observation, predictions, view):
    """Synthetic upper bound for a two-step prefix. Never issue or approve a live command."""
    gate = risk.assess(q, view)
    result = dict(**FLAGS, choice=None, status=gate["reason"], costs={})
    if gate["status"] != "eligible" or gate.get("synthetic") is not True:
        return dict(result, status="missing" if gate["status"] == "eligible" else gate["reason"])
    if (q["room"] < 2 or q["gold"] < 2*q["price"] or
            any(observation.get(k) is not False for k in ("overflow", "unsettled", "core", "merge"))):
        return dict(result, status="inventory")
    remaining = gate["remainingMs"]
    ready = gate["readyMs"]
    refresh = round(risk.PrepClock()._reserve_for("refresh", False)*1000)-ready
    required = dict(end=gate["requiredMs"], refresh=gate["requiredMs"]+refresh+gate["scanMs"],
                    changed=gate["requiredMs"]+gate["buyMs"]+gate["scanMs"])
    best = 0.
    for key in ACTIONS:
        cost = .4*(1-min(view["scores"].values()))+.05*(required[key]-ready)/(remaining-ready)
        result["costs"][key] = cost
        pred = predictions.get(key)
        if (not pred or pred.get("supported") is not True or remaining <= required[key]
                or (key == "end" and observation.get("full") is not True)):
            continue
        utility = pred["value"]-cost
        if isfinite(utility) and utility > best:
            result["choice"], best = key, utility
    return dict(result, required=required, remaining=remaining, status="review" if best else "abstain")
