"""Rank eligible, incremental moves with candidate-specific recognition and timing evidence.

No device access, sale, fallback action or implicit confirmation. The caller is
responsible for verifying the baseline and obtaining fresh, legal proposals.
"""
from dataclasses import dataclass, replace
from math import isfinite

import ark_move_policy as policy
from ark_move_audit import validate_boards
from ark_route_cost import active_links, operators
from desktop_clock import PrepClock


@dataclass(frozen=True)
class Evidence:
    uid: int
    source: str
    destination: str
    facing: str
    legal: bool
    empty: bool
    source_score: float
    target_score: float
    direction_score: float
    check_ms: int


def _score(x):
    return type(x) in (int,float) and 0<=x<=1 and isfinite(x)


def protected(board,links,owners):
    """Require an explicit reserve inventory, including a confirmed empty one."""
    if not isinstance(owners,(list,tuple,set,frozenset)):
        raise ValueError("Missing summon inventory")
    field = operators(board)
    if any(type(u) is not int or u not in field for u in owners):
        raise ValueError("Unresolved summon owner")
    return (set(owners) | {p[5] for p in board if p[3]=="token"}
            | {uid for pair in active_links(board,links) for uid in pair})


def evaluate(model,boards,frame,*,links,owners,evidence,clock=None):
    """Always return the original option number, even when exclusions precede it."""
    def hold(reason):
        return dict(index=0,reason=reason,ranking=[])
    try:
        validate_boards(boards)
        if not isinstance(frame,policy.Frame) or frame.own is not True:
            return hold("stop")
        if frame.unresolved_sale is not False or frame.sale_required is not False:
            return hold("sale")
        if type(frame.scores) is not dict or not all(map(_score,frame.scores.values())):
            return hold("recheck")
        clock = clock or PrepClock()
        initial = policy.rank(model,[boards[0]],frame,clock=clock)
        if initial["reason"]!="retain":
            return hold(initial["reason"])
        avoid = protected(boards[0],links,owners)
        if type(evidence) is not list or len(evidence)!=len(boards)-1:
            return hold("unbound")
        for net in [model["full"],*model["folds"].values()]:
            if any(type(net[k]) is not int or net[k]<1 for k in ("gains","losses")):
                return hold("support")
        results = []
        for i,(board,ev) in enumerate(zip(boards[1:],evidence,strict=True),1):
            old,new = policy.moved(boards[0],board)
            if (not isinstance(ev,Evidence) or type(ev.uid) is not int
                    or (ev.uid,ev.source,ev.destination,ev.facing)!=(old[0],old[1],new[1],new[2])):
                return hold("unbound")
            if old[0] in avoid:
                results.append(dict(index=i,veto="protected"))
                continue
            if ev.legal is not True or ev.empty is not True:
                results.append(dict(index=i,veto="tile"))
                continue
            scores = (ev.source_score,ev.target_score,ev.direction_score)
            if (not all(map(_score,scores)) or min(scores)<.95
                    or type(ev.check_ms) is not int or not 0<ev.check_ms<=215000):
                results.append(dict(index=i,veto="recheck"))
                continue
            # Charge the complete verification interval once after taking
            # the more restrictive clock. Never renew time from a stale HUD.
            available = initial["remainingMs"]-ev.check_ms
            if available<=initial["requiredMs"]:
                results.append(dict(index=i,veto="deadline"))
                continue
            merged = dict(frame.scores)
            for key,score in zip(("identity","position","facing"),scores,strict=True):
                merged[key] = min(merged[key],score)
            view = replace(frame,scores=merged,hud_ms=available+frame.age_ms)
            decision = policy.rank(model,[boards[0],board],view,clock=clock)
            if decision["reason"] not in ("review","retain") or len(decision["ranking"])!=1:
                return hold("invalid")
            row = decision["ranking"][0]
            results.append(dict(row,index=i,cost=decision["cost"],remainingMs=available))
        pick = max((r for r in results if r["veto"] is None),key=lambda r:r["utility"],default=None)
        return dict(index=pick["index"] if pick else 0,reason="review" if pick else "retain",ranking=results)
    except (ValueError,KeyError,AttributeError,IndexError,TypeError,ArithmeticError):
        return hold("invalid")
