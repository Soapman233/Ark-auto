"""Offline first paid change, standard Jessica/Leithanien from round 10.

Input is one row per opening AFTER independent ledger and replay checks.
The feature function reads only the pre-action projection. Fold inputs,
development openings and deployment permissions must remain separate.
"""
from math import isfinite

if __package__:
    from . import ark_branch_rank as rank, ark_standard_purchase as standard
else:
    import ark_branch_rank as rank
    import ark_standard_purchase as standard

STYLE = "leithanien"
FIELDS = (*standard.DELTAS, "round", "lp", "cashReserve", "extraSpend")
check = rank.require


def features(style, pre, *, styles=None, catalog=None):
    check(style == STYLE, "wrong formation")
    if pre is None:
        return None
    info = standard.inspect(style, pre, styles=styles, catalog=catalog)
    check(info["squadProfileAndRound"], "wrong profile or too early")
    own = pre["fixture"]["state"]["self"]
    check(own["lp"] >= 8 and own["deployCount"] > 0 and None in own["hand"], "ineligible purchase")
    shop = own["shop"]

    def price(a):
        kind = a["kind"]
        if kind == "buy":
            return shop["slots"][a["idx"]]["price"]
        if kind == "level":
            return shop["upgradePrice"]
        if kind == "refresh":
            return shop["refreshPrice"]
        check(kind == "end", "unsupported comparison")
        return 0

    new, old = price(pre["action"]), price(pre["original"])
    return dict(**info["differences"], round=float(info["round"]), lp=float(own["lp"]),
                cashReserve=float(own["funds"] - new), extraSpend=float(new - old))


def outcome(arm):
    check(arm["hidden"] is None and arm["hiddenReached"] is None, "no hidden round in standard mode")
    score = rank.utility(arm, rank.STANDARD)
    check(all(type(arm[k]) is int and arm[k] >= 0 for k in ("life", "lpLost", "leaks")), "invalid counters")
    return dict(utility=score, win=arm["win"], alive=arm["alive"], formedWin=arm["formed"] and arm["win"],
                passed=arm["passed"], life=arm["life"], lpLost=arm["lpLost"], leaks=arm["leaks"])


def paired(seed, x, base, first):
    """Both arms use the same initial state. A null feature row must not change play."""
    check(type(seed) is int and seed >= 0, "invalid block identity")
    a, b = outcome(base), outcome(first)
    check(x is not None or a == b, "outcome changed without a decision")
    harm = [k for k in ("win", "alive", "formedWin", "passed", "life") if b[k] < a[k]]
    harm.extend(k for k in ("lpLost", "leaks") if b[k] > a[k])
    return dict(seed=seed, x=x, benefit=b["utility"] - a["utility"], risk=1 if harm else -1, harm=harm)


def _validate(x):
    check(set(x) == set(FIELDS) and all(type(v) in (int, float) and isfinite(v) for v in x.values()),
          "bad feature projection")
    check(10 <= x["round"] <= 14 and x["lp"] >= 8 and x["cashReserve"] >= 0, "outside fitted domain")


def fit(rows):
    """Fit one local candidate. No seed or terminal label enters the feature vector."""
    check(len({r["seed"] for r in rows}) == len(rows), "repeated opening")
    samples = [r for r in rows if r["x"] is not None]
    for r in samples:
        _validate(r["x"])
        check(type(r["risk"]) is int and r["risk"] in (-1, 1)
              and type(r["benefit"]) in (float, int) and isfinite(r["benefit"]), "bad labels")
    signs = sorted({r["risk"] for r in samples})

    def regress(k):
        return rank.fit([(r["x"], r[k]) for r in samples]) if samples else None

    return dict(benefit=regress("benefit"), risk=regress("risk") if len(signs) == 2 else None,
                riskSigns=signs, threshold=rank.THRESHOLD, n=len(samples), seeds=len(rows))


def predict(model, x):
    if x is None:
        return dict(eligible=False, benefit=None, risk=None, reference=False, guarded=False)
    _validate(x)
    signs = model["riskSigns"]
    check(signs in ([], [-1], [1], [-1, 1]) and all(type(i) is int for i in signs)
          and (signs == [-1, 1]) == (model["risk"] is not None)
          and model["threshold"] == rank.THRESHOLD, "invalid risk gate")
    gain = rank.score(model["benefit"], x) if model["benefit"] is not None else 0.
    risk = rank.score(model["risk"], x) if len(signs) == 2 else float(signs[0]) if signs else None
    check(isfinite(gain) and (risk is None or isfinite(risk)), "nonfinite score")
    reference = gain > rank.THRESHOLD
    return dict(eligible=True, benefit=gain, risk=risk, reference=reference,
                guarded=reference and signs == [-1, 1] and risk < 0)


def out_of_fold(rows):
    check(len({r["seed"] for r in rows}) == len(rows), "repeated opening")
    return [dict(seed=r["seed"], **predict(fit(rows[:i] + rows[i+1:]), r["x"]))
            for i, r in enumerate(rows)]
