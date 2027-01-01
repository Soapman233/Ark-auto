"""Read-only comparison of Ark-Auto's preference and the desktop's original shortlist.

For analysis only. Receipts from a later frame cannot be backfilled as inputs.
No controller, device calls, or command encoding.
"""
import math
from ark_policy import KINDS, decide, preference, number


def inputs(state, pair, count, selected):
    """Accept one 0.4.0 co-op response before any guard or specialist override."""
    own = state["self"]
    if state["config"]["modeId"] != "mode_multi_abyss" or own["bandId"] != "band_bonus":
        raise ValueError("unsupported-seat")
    if (type(pair["version"]) is not int or pair["version"] != 1
            or type(count) is not int or type(pair["count"]) is not int or count != pair["count"] or count < 2):
        raise ValueError("invalid-shortlist")
    best, second, rival = (pair[k] for k in ("first", "second", "rival"))
    if rival is None:
        raise ValueError("no-rival")
    for item in (best, second, rival):
        if (type(item["index"]) is not int or not 0 <= item["index"] < count
                or not number(item["logit"]) or item["action"]["kind"] not in KINDS):
            raise ValueError("invalid-shortlist")
    def order(item):
        return -item["logit"], item["index"]
    if (not order(best) < order(second) <= order(rival)
            or best["index"] in (second["index"], rival["index"])
            or (second["index"] == rival["index"]) != (second == rival)
            or (second["action"]["kind"] != best["action"]["kind"]) != (second == rival)):
        raise ValueError("invalid-ranking")
    if best["action"] != selected:
        raise ValueError("changed-after-ranking")
    if not isinstance(own["hand"], list) or len(own["hand"]) != 10:
        raise ValueError("unknown-hand")
    context = dict(round=state["match"]["round"], gold=own["funds"], life=own["lp"],
                   room=own["hand"].count(None))
    kinds = [KINDS.index(item["action"]["kind"]) for item in (best, rival)]
    gap = best["logit"] - rival["logit"]
    if not math.isfinite(gap):
        raise ValueError("invalid-ranking")
    return context, kinds, gap


def shadow(model, state, pair, count, selected, *, own=None, remaining=None, ready_reserve=None,
           evidence=(None, None)):
    """Report the model's estimate separately from whether risk review would allow it."""
    result = dict(offline=True, deviceInputs=0, authorized=False, verifiedLive=False)
    try:
        context, kinds, gap = inputs(state, pair, count, selected)
        decision = decide(model, context, kinds, gap, own=own, remaining=remaining,
                          ready_reserve=ready_reserve, evidence=evidence)
        estimate = decision.pop("estimate", None) or preference(model, context, kinds, gap)
        return dict(result, estimate=estimate, risk=decision)
    except (KeyError, IndexError, TypeError, ValueError, ArithmeticError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else "incomplete-evidence"
        return dict(result, risk=dict(decision="stop", reason=reason))
