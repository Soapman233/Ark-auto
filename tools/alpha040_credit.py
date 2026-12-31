"""Outcome-only credit for the offline four-seat experiment. Never an input to the sampler."""
from collections import Counter
from functools import lru_cache
from pathlib import Path

from alpha040_lineups import digest, read, require
from alpha040_ppo import VOCAB

VERSION = "end-board-1"


def signature():
    return {"version": VERSION, "sha256": digest(Path(__file__))}


@lru_cache(maxsize=1)
def bonds():
    return read(VOCAB)["bonds"]


def trajectory(run, game, style, lookup):
    """Only use one seat. Normal and elite cards share a name but keep distinct token IDs."""
    targets = set(style["core"])
    bond = bonds().index(style["main"]) + 1
    rows = []
    for s in range(game["start"], game["start"]+game["n"]):
        start,end = map(int,run.toff[s:s+2])
        f = run.tf[start]
        a = int(run.koff[s])+int(run.a[s])
        units = {}
        active = None
        for offset,u in enumerate(run.ti[start:end]):
            typ,ident = int(u[0]),int(u[1])
            if typ==1 and lookup.get(ident) in targets:
                age = round(float(run.tf[start+offset,6])*14)
                units.setdefault(lookup[ident],[]).append((ident,offset,int(u[11]),age))
            elif typ==3 and ident==bond:
                value = float(run.tf[start+offset,1])
                require(active is None and value in (0,1),"Invalid bond token")
                active = bool(value)
        require(active is not None,"Missing main bond")
        field = {name for name,pieces in units.items() if any(u[2]==1 for u in pieces)}
        card = int(run.cA[a])
        rows.append(dict(step=s, rnd=int(run.round[s]), action=int(run.ct[a]),
                         card=card, item=int(run.cI[a]), pointer=int(run.cp[a,0]),
                         name=lookup.get(card), units=units, field=field,
                         joint=active and len(field)>=2, funds=round(float(f[1])*20),
                         room=round(float(f[9])*10), lp=round(float(f[2])*40),
                         counts=tuple(round(float(f[i])*n) for i,n in ((7,10),(8,3),(6,16)))))
    return rows


def confirmed(before, after, delta):
    return (before["rnd"]==after["rnd"] and
            tuple(b-a for a,b in zip(before["counts"],after["counts"]))==delta)


def returns_to_shop(rows, targets):
    """Require two action receipts and one unambiguous new copy throughout the interval."""
    for i,buy in enumerate(rows[:-1]):
        name = buy["name"]
        if (buy["action"]!=1 or buy["item"] or name not in targets or name in buy["units"]
                or not confirmed(buy,rows[i+1],(1,0,0))):
            continue
        cost = buy["funds"]-rows[i+1]["funds"]
        fielded = False
        for j in range(i+1,len(rows)-1):
            sell,after = rows[j:j+2]
            pieces = sell["units"].get(name,())
            if sell["rnd"]!=buy["rnd"] or len(pieces)!=1:
                break
            card,pos,area,age = pieces[0]
            if card!=buy["card"] or age!=0 or area not in (1,2):
                break
            fielded |= area==1
            if sell["action"]==2 and sell["name"]==name:
                if (sell["card"]==card and sell["pointer"]==pos and name not in after["units"]
                        and confirmed(sell,after,(0,1,0))):
                    yield dict(buy=buy["step"],sell=sell["step"],name=name,rnd=sell["rnd"],
                               net=after["funds"]-sell["funds"]-cost,fielded=fielded,
                               pressure=sell["funds"]<3 or sell["room"]<2 or sell["lp"]<5)
                break


def assign(rows, style):
    """Compute delayed targets after the match, never change the action set or a sell price."""
    stats = Counter()
    bonus = {}
    rounds = {}
    for row in rows:
        rounds[row["rnd"]] = row
    for event in returns_to_shop(rows,set(style["core"])):
        stats["singleCopyResale"] += 1
        stats["neverFielded"] += not event["fielded"]
        if style["id"]=="meter" or event["net"]>=0 or event["pressure"]:
            continue
        # Charge the original choice only, never suppress a later emergency sale.
        bonus[event["buy"]] = -.30 if event["fielded"] else -.65
        stats["lossyBuy"] += 1
    # Credit maintaining a joint board over two distinct round-end observations.
    # If a round is missing, do not infer a failure from the missing screen.
    streak = {r:float(row["joint"] and rounds[r+1]["joint"])
              for r,row in rounds.items() if 9<=r<=13 and r+1 in rounds}
    stats["pairedRounds"] = len(streak)
    stats["heldPairs"] = int(sum(streak.values()))
    for pre,post in zip(rows,rows[1:]):
        rnd = pre["rnd"]
        if (not 9<=rnd<=13 or pre["rnd"]!=post["rnd"] or pre["action"] not in (2,7,15)
                or not pre["joint"] or post["joint"] or rounds[rnd]["joint"]
                or pre["funds"]<3 or pre["room"]<2 or pre["lp"]<5 or style["id"]=="meter"):
            continue
        if pre["action"]==2 and not confirmed(pre,post,(0,1,0)):
            continue
        # Evaluate a lasting loss only once, at the final transition of that round.
        if not any(v["rnd"]==rnd and v["step"]>pre["step"] and v["joint"] for v in rows):
            bonus[pre["step"]] = -.40
            stats["brokenPairs"] += 1
    return bonus,streak,dict(stats)


def targets(run, game, style, lookup):
    return assign(trajectory(run,game,style,lookup),style)
