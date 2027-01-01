"""Audit a hypothetical hidden-round plan from a real starting inventory.

This module only consumes immutable data. A successful audit bounds the number
of steps. It cannot confirm visibility, fresh readings or device execution.
"""
from collections import Counter
from dataclasses import dataclass
from math import isfinite

from ark_own_board import features
from desktop_clock import PrepClock


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def positive(v):
    return type(v) is int and v>0


def stacks(board):
    return Counter((p[5],p[4]) for p in board if p[3]=="token")


def operators(board):
    return {p[0]:p[4] for p in board if p[3]=="chess"}


def _tile(key):
    return tuple(map(int,key.split(",")))


def active_links(original, pairs):
    """Restrict historical pair hints before a no-swap experiment only."""
    features(original)
    active = operators(original)
    keep = []
    require(isinstance(pairs,list),"unreadable links")
    for pair in pairs:
        require(type(pair) is list and len(pair)==2 and all(map(positive,pair)) and pair[0]!=pair[1],
                "bad link")
        if all(u in active for u in pair):
            keep.append(list(pair))
    return keep


def _cell(v):
    return type(v) is tuple and len(v)==2 and all(type(n) is int for n in v)


@dataclass(frozen=True)
class Cost:
    steps: int
    drops: int
    withdrawals: int
    kept: int
    milliseconds: int


def estimate(original, target, hand, steps, allowed, *, clock=None):
    """Check the planner's path independently, treating token stack IDs as local.

    Only unchanged operator rosters and token types are considered. Empty-cell
    moves and temporary bench moves are possible. No sales, automatic placement
    of untracked pieces, swaps into occupied cells, or changes of owner.
    """
    features(original)
    features(target)
    ids = operators(original)
    require(operators(target)==ids, "roster")
    require(len(hand)==10 and isinstance(steps,(tuple,list)) and len(steps)<=100, "capacity")
    require(all(_tile(p[1]) in allowed for p in [*original,*target]), "uncalibrated")
    field = {p[0]:(_tile(p[1]),p[2],p[3],p[4],p[5]) for p in original}
    used = set(field)
    slots = [None]*10
    total = stacks(original)
    for i,p in enumerate(hand):
        if p is None:
            continue
        require(isinstance(p,dict) and positive(p.get("u")) and p["u"] not in used, "hand identity")
        used.add(p["u"])
        if p.get("k")=="token":
            pair = p.get("o"),p.get("id")
            n = p.get("n")
            require(positive(pair[0]) and pair[0] in ids and positive(n) and pair not in slots, "stack")
            total[pair] += n
            slots[i] = pair
        else:
            require(p.get("k")=="chess", "unknown hand piece")
            slots[i] = p["u"]
    requested = stacks(target)
    require(requested<=total, "summon inventory")
    retained = total-requested
    # Unused stacks may stay in the same hand slot. Do not silently bench
    # a deployed summon or consume only part of a stack to make a plan fit.
    for pair,n in retained.items():
        require(pair in slots and hand[slots.index(pair)]["n"]==n==total[pair], "missing summon")
    withdrawn = 0
    stored = {}
    for step in steps:
        u,src,dst,idx,facing = step.uid,step.source,step.target,step.hand_slot,step.direction
        require(positive(u) and (u in field or u in stored), "unknown mover")
        require((src is None or _cell(src)) and (dst is None or _cell(dst)), "invalid tile")
        if src is None:
            require(type(idx) is int and 0<=idx<10 and slots[idx]==u and u in stored, "hand origin")
            piece = stored.pop(u)
            slots[idx] = None
        else:
            require(u in field and field[u][0]==src and src in allowed, "unexpected source")
            piece = field.pop(u)
        if dst is None:
            require(src is not None and type(idx) is int and 0<=idx<10 and facing is None, "withdrawal")
            stack = (piece[4],piece[3]) if piece[2]=="token" else None
            if stack:
                withdrawn += 1
            else:
                # A benched summoner loses its entire stack in Track.bench.
                # This would require a separate check of newly generated tokens.
                require(not any(o==u for o,_ in total), "summoner benched")
                stored[u] = piece
            expected = (slots.index(stack) if stack and stack in slots else
                        max((i for i,v in enumerate(slots) if v is None),default=-1))
            require(idx==expected, "no verified slot")
            slots[idx] = stack or u
        else:
            require(u in ids and (src is None or idx is None) and dst in allowed
                    and not any(q[0]==dst for q in field.values())
                    and facing in ("UP","DOWN","RIGHT","LEFT"), "occupied or unknown destination")
            field[u] = (dst,facing,*piece[2:])
    expected = {u:(_tile(key),d,k,c,o) for u,key,d,k,c,o in target if k=="chess"}
    require(field==expected and not stored, "unfinished layout")
    require({v for v in slots if isinstance(v,tuple)}==set(total), "missing stack")
    n = sum(requested.values())
    seconds = (clock or PrepClock()).layout_reserve(len(steps)+n,boss=True)
    require(type(seconds) in (int,float) and isfinite(seconds) and seconds>0,"clock")
    return Cost(len(steps),n,withdrawn,sum(retained.values()),round(seconds*1000))
