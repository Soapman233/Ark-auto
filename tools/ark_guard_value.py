"""Offline policy for a short purchase plan plus an optional continuing sale guard."""
from math import fsum
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from ark_policy import Evidence, action_veto, number

ARMS = ("refresh","buy","deploy","safe-refresh","safe-buy")
TARGETS = ("save","loss","main","entry","next","alive","extraSale","lostCore","formation","work")
FEATURES = ("bias","late","round","gold","room","tight","life","critical","open","medic",
            "boardCore","handCore","silver","pepe","amiya","mon3tr","onBoardAndFull",
            "isCore","tier","high","healing","after","lowAfter","free","scarce","level")
RULE = dict(ridge=12.,margin=.015,minVotes=4,minSaves=2,loss=1.4,risk=.075,life=.05)
VERSION = "ark-guard-1"


def check(ok):
    if not ok:
        raise ValueError("Invalid guard observation or model")


def features(q):
    c, = q["choices"]
    check(all(type(q[k]) is int and q[k]>=0 for k in (
        "round","gold","room","life","units","capacity","healers","free","level")) and
        8<=q["round"]<=13 and 0<q["life"] and 0<q["room"]<=10 and 0<q["level"]<=6
        and 0<=q["units"]<=q["capacity"]<=10 and type(q["core"]) is bool and c["kind"]=="buy"
        and type(c["price"]) is int and 0<=c["price"]<=q["gold"]
        and type(c["tier"]) is int and 1<=c["tier"]<=6 and type(c["medic"]) is bool)
    held = q["held"]
    codes = {u["base"] for u in held}
    check(0<len(held)==len(codes) and codes<={207,211,235,247}
          and all(type(u["zone"]) is int and u["zone"] in (1,2) for u in held))
    board = sum(u["zone"]==1 for u in held)
    free = q["units"]<q["capacity"]
    after = q["gold"]-c["price"]
    return [float(x) for x in (1,q["round"]>=11,(q["round"]-8)/5,q["gold"]/20,q["room"]/10,
        q["room"]<=2,q["life"]/20,q["life"]<=8,free,min(q["healers"],3)/3,board,len(held)-board,
        211 in codes,207 in codes,247 in codes,235 in codes,board>0 and not free,q["core"],
        c["tier"]/6,c["tier"]>=4,c["medic"],after/20,after<=2,q["free"]>0,q["offers"]<=2,q["level"]/6)]


def effect(w,x):
    check(len(w)==len(x)==len(FEATURES) and all(len(v)==len(TARGETS) for v in w))
    y = {key:fsum(row[j]*value for row,value in zip(w,x)) for j,key in enumerate(TARGETS)}
    check(all(map(number,y.values())))
    score = (max(y["save"],0)-RULE["loss"]*max(y["loss"],0)+.30*y["main"]+.12*y["entry"]
             +.18*y["next"]+.14*y["alive"]-.12*max(y["extraSale"],0)
             -.16*max(y["lostCore"],0)+.012*y["formation"]-.002*max(y["work"],0))
    return score,y


def choose(model,q):
    check(model["version"]==VERSION and model["rule"]==RULE and model["offline"] is True
          and model["features"]==list(FEATURES) and model["targets"]==list(TARGETS)
          and set(model["heads"])==set(ARMS[1:]))
    x = features(q)
    candidates = {}
    for arm in ARMS[1:]:
        h = model["heads"][arm]
        score,y = effect(h["w"],x)
        check(len(h["folds"])==5)
        votes = sum(effect(w,x)[0]>0 for w in h["folds"])
        if h["saves"]<RULE["minSaves"]:
            veto = "support"
        elif max(y["extraSale"],y["lostCore"])>RULE["risk"]:
            veto = "core"
        elif min(y["next"],y["alive"]) < -RULE["life"] or min(y["main"],y["entry"]) < -.035:
            veto = "survival"
        elif votes<RULE["minVotes"] or score<=RULE["margin"]:
            veto = "uncertain"
        else:
            veto = None
        candidates[arm] = dict(score=score,votes=votes,estimate=y,veto=veto)
    best = max((a for a in candidates if candidates[a]["veto"] is None),
               key=lambda a:candidates[a]["score"],default="refresh")
    return dict(plan=best,candidates=candidates)


def review(pick, *, own, same, settled, pendingSale, seconds, reserve, age, evidence):
    """Abstain on ambiguity. Only the next step can be reviewed, never issue a sequence."""
    if own is not True or not all(number(v) and v>0 for v in (seconds,reserve)):
        return "stop"
    if settled is not True or pendingSale is not False:
        return "hold"
    if same is not True or not number(age) or not 0<=age<1:
        return "recheck"
    slack = seconds-reserve-age
    if slack<=0 or pick["plan"]=="refresh":
        return "hold"
    arm = pick["plan"]
    if arm not in ARMS[1:] or not isinstance(evidence,Evidence) or evidence.identity_verified is not True:
        return "recheck"
    # Estimate the time of a whole plan, but re-read and authorize every actual step independently.
    if action_veto(3 if arm=="safe-refresh" else 1,evidence,slack=slack):
        return "recheck"
    choice = pick["candidates"][arm]
    cost = .3*(1-evidence.confidence)+.06*evidence.seconds/slack
    if choice["veto"] is not None or choice["score"]-cost<=RULE["margin"]:
        return "hold"
    return "review"
