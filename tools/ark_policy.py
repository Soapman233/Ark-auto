"""Ark-Auto paired outcome policy. Pure, read-only decisions with no device calls.

A score is the predicted difference in shared team return if the runner
changes one economic choice. It is neither an OCR score nor a win probability.
"""
from dataclasses import dataclass
import math

KINDS = ("end", "buy", "sell", "refresh", "level", "freeze", "field", "bench", "equip")
VERSION = "ark-pair-1"
WIDTH = 5*len(KINDS) + 1
REWARDS = (.4, .1, .5)


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def features(state, actions, gap):
    """Signed alternative minus original. No seed, card ID, future or outcome."""
    a, b = actions
    if (not all(type(x) is int and 0 <= x < len(KINDS) for x in (a,b)) or a == b
            or not {a,b}.intersection((0,2,7,8)) or not number(gap) or gap < 0):
        raise ValueError("Unsupported action pair")
    rnd, gold, room, life = (state[k] for k in ("round","gold","room","life"))
    if (type(rnd) is not int or not 6 <= rnd <= 13 or not number(gold) or not 0 <= gold <= 2
            or type(room) is not int or not 0 <= room <= 10 or type(life) is not int or life <= 0):
        raise ValueError("Unsupported economic state")
    context = (1., float(gold == 0), float(rnd >= 10), float(room <= 1), float(life <= 8))
    row = [0.] * WIDTH
    for k, sign in ((a,-1), (b,1)):
        for j, value in enumerate(context):
            row[5*k+j] = sign * value
    row[-1] = -gap / (1 + gap)
    return row


def preference(model, state, actions, gap):
    """Require evidence from distinct games and stability to leaving one out."""
    if model.get("version") != VERSION or model.get("weights") != list(REWARDS):
        raise ValueError("Unexpected policy")
    x = features(state, actions, gap)
    def dot(w):
        if len(w) != WIDTH or not all(number(y) for y in w):
            raise ValueError("Invalid coefficient")
        return math.fsum(a*b for a,b in zip(w,x))
    effect = dot(model["coef"])
    estimates = [dot(w) for w in model["leaveOneOut"]]
    n = len(estimates)
    if n < 2 or n != model["games"]:
        raise ValueError("Incomplete uncertainty estimates")
    mean = math.fsum(estimates)/n
    se = math.sqrt((n-1)/n*math.fsum((v-mean)**2 for v in estimates))
    key = "-".join(map(str, sorted(actions)))
    support = model["informativeGames"].get(key,0)
    if type(support) is not int or not 0 <= support <= n:
        raise ValueError("Invalid evidence count")
    return dict(effect=effect, jackknifeSE=se, support=support,
                switch=support >= 3 and min(estimates) > 0 and effect > 2*se)


@dataclass(frozen=True)
class Evidence:
    """Observed confidence of the required UI element and total action time."""
    confidence: float | None
    seconds: float | None
    identity_verified: bool = False
    sole_core: bool | None = None
    conflict: bool = False


def action_veto(kind, observation, *, slack):
    """Evaluate an observation without requiring a policy score or a second action."""
    if type(kind) is not int or not 0 <= kind < len(KINDS):
        return "unknown-action"
    if not isinstance(observation, Evidence):
        return "missing-observation"
    if not number(slack):
        return "clock"
    if not number(observation.seconds) or observation.seconds <= 0:
        return "unmeasured-duration"
    if observation.seconds >= slack:
        return "deadline"
    if observation.conflict is not False:
        return "conflicting-identity"
    if kind == 2 and (observation.identity_verified is not True or observation.sole_core is not False):
        return "unsafe-sale"
    if not number(observation.confidence) or not .95 <= observation.confidence <= 1.:
        return "uncertain-observation"
    return None


def decide(model, state, actions, gap, *, own, remaining, ready_reserve, evidence):
    """Return an advisory index or abstain. Never send input or assume Ready succeeded."""
    if own is not True:
        return dict(decision="stop", reason="unverified-turn")
    if (not number(remaining) or not number(ready_reserve) or remaining <= 0 or ready_reserve <= 0):
        return dict(decision="stop", reason="clock")
    slack = remaining-ready_reserve
    if slack <= 0:
        return dict(decision="ready", reason="reserve")
    if len(evidence) != 2 or len(actions) != 2:
        raise ValueError("One observation per legal action is required")
    blocked = [action_veto(kind, obs, slack=slack) for kind,obs in zip(actions,evidence)]
    # A rejected original action is never permission to perform another.
    # Ask for a new observation instead of opening a stale transaction.
    if blocked[0]:
        return dict(decision="ready" if blocked[0] == "deadline" else "recheck",
                    reason=blocked[0])
    estimate = preference(model, state, actions, gap)
    index = int(estimate["switch"] and blocked[1] is None)
    return dict(decision="prefer", index=index, estimate=estimate, vetoes=blocked)
