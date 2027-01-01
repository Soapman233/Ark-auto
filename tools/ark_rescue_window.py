"""Offline post-search review. Even "review" is not a desktop command."""
from dataclasses import dataclass
from math import ceil

import ark_rescue as rescue
from ark_own_board import features
from ark_policy import Evidence
from desktop_clock import PrepClock

SCORES = ("seat", "stage", "round", "timer", "identity", "position", "facing")


@dataclass(frozen=True)
class Observation:
    # Elapsed runs from the old frame through the replacement observation,
    # including the preview. Age starts at the newer HUD observation.
    initial_ms: int
    elapsed_ms: int
    hud_ms: int
    age_ms: int
    own: bool
    same: bool
    settled: bool
    peers: bool
    identity: bool
    conflict: bool
    pending_sale: bool
    needs_sale: bool
    scores: dict


@dataclass(frozen=True)
class Route:
    # Target includes every summon. Count steps from the actual screen,
    # including withdrawals, transit and separate summons, not from keep.
    target: list
    steps: int
    drops: int
    extra_ms: int
    checked: bool


def _map(board):
    features(board)
    return {uid:(p,d,k,c,o) for uid,p,d,k,c,o in board}


def _decision(model,confirm,result):
    trials = result["trials"]
    boards = result["boards"]
    if not 1<=len(trials)==len(boards)<=5 or not all(len(t)==6 for t in trials):
        raise ValueError("Unusable search")
    seen = set()
    def probe(j,k):
        seen.add((j,k))
        return trials[j][k]
    pick = rescue.select(model,confirm,result["ways"],list(range(1,len(boards))),probe)
    if seen!={(j,k) for j,ts in enumerate(trials) for k,t in enumerate(ts) if t is not None}:
        raise ValueError("Unexpected preview access")
    j = pick["index"]
    if not j:
        return None,None
    old,new = _map(boards[0]),_map(boards[j])
    if set(old)!=set(new) or any(a[2:]!=new[u][2:] for u,a in old.items()):
        raise ValueError("Changed roster")
    changed = [u for u,a in old.items() if a!=new[u]]
    if (len(changed)!=1 or new[changed[0]][2]!="chess" or
            new[changed[0]][0] in {a[0] for a in old.values()}):
        raise ValueError("Not a single move to an empty cell")
    return rescue.full.choose(confirm,dict(ways=result["ways"],options=[
        dict(kind="keep",moved=0,trials=trials[0]),dict(kind="single",moved=1,trials=trials[j])])),new


def review(model,confirm,reply,route,obs,*,clock=None):
    """Use the weaker of the original and refreshed clock, charging time once."""
    if not isinstance(obs,Observation) or obs.own is not True:
        return "stop"
    if obs.settled is not True or obs.pending_sale is not False or obs.needs_sale is not False:
        return "hold"
    if (obs.same is not True or obs.peers is not True or obs.identity is not True or obs.conflict is not False
            or type(obs.scores) is not dict or set(obs.scores)!=set(SCORES)
            or any(type(v) not in (int,float) or not .95<=v<=1 for v in obs.scores.values())):
        return "recheck"
    if (any(type(t) is not int or not 0<t<=215000 for t in (obs.initial_ms,obs.elapsed_ms,obs.hud_ms))
            or type(obs.age_ms) is not int or not 0<=obs.age_ms<1000):
        return "recheck"
    if (not isinstance(reply,dict) or reply.get("timeout") is not False
            or type(reply.get("wallUs")) is not int or not 0<reply["wallUs"]<3000000):
        return "hold"
    if obs.elapsed_ms < ceil(reply["wallUs"]/1000):
        return "recheck"
    try:
        choice,target = _decision(model,confirm,reply["result"])
        if choice is None:
            return "hold"
        if (not isinstance(route,Route) or route.checked is not True or _map(route.target)!=target
                or type(route.steps) is not int or not 0<=route.steps<=100
                or type(route.drops) is not int or route.drops!=sum(a[2]=="token" for a in target.values())
                or type(route.extra_ms) is not int or not 0<=route.extra_ms<=215000):
            return "recheck"
    except (ValueError,TypeError,KeyError,AttributeError,IndexError,OverflowError):
        return "recheck"
    clock = PrepClock() if clock is None else clock
    reserve = clock.layout_reserve(0,boss=True)
    # Provision each separate drop as another move. Longer measured checks
    # and all non-layout work belong in extra_ms. This is a prospective cost.
    need = clock.layout_reserve(route.steps+route.drops,boss=True)
    budget = min(obs.initial_ms-obs.elapsed_ms,obs.hud_ms)-obs.age_ms
    if budget<=round(1000*need)+route.extra_ms:
        return "hold"
    seconds = need-reserve+route.extra_ms/1000
    if seconds<=0:
        return "hold"
    return rescue.full.review(choice,own=obs.own,same=obs.same,settled=obs.settled,
        pending_sale=obs.pending_sale,sale_required=obs.needs_sale,elapsed=obs.elapsed_ms/1000,
        remaining=min(obs.initial_ms,obs.hud_ms+obs.elapsed_ms)/1000,
        reserve=reserve,age=obs.age_ms/1000,evidence=Evidence(min(obs.scores.values()),seconds,True))
