"""Measure whether simultaneous core units and the active main bond survive until R14."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_lineups import PARTIES, CATALOG, checked, digest, read, require, styles
from alpha040_ppo import VOCAB, core_ids
from alpha040_explore_report import campaign_arms, validate_splits
from alpha040_lineup_report import outcomes, compare


def transitions(sequence):
    """Record falling edges and distinguish recovered transitions from the final loss."""
    last = max((i for i,step in enumerate(sequence) if step["joint"]), default=-1)
    return [dict(before, recovered=i<last, sameRound=before["round"]==after["round"])
            for i,(before,after) in enumerate(zip(sequence,sequence[1:]))
            if before["joint"] and not after["joint"]]


def layout_failures(matches, stats):
    events = []
    for seed, group in matches.items():
        for seat, game in group.items():
            for pick in game["real"]["picks"]:
                require(len(pick) == 7, "Unknown placement format")
                if pick[-1] is not None:
                    events.append(dict(seed=seed, seat=seat, round=pick[0], reason=pick[-1]))
    require(len(events) == stats["fallback"] and not stats["errors"], "Unaudited placement failure")
    return events


def scan(root, party, phase, catalog, lookup, bonds, np):
    folder = root/party/phase
    plan = read(folder/"plan.json")
    done = read(folder/"completed.json")
    meta = read(folder/"tok.json")
    raw = read(folder/"games.json")
    require(done["offline"] and not done["verifiedLive"] and done["deviceInputs"] == 0
            and plan["party"] == party and plan["phase"] == phase and plan["catalog"] == digest(CATALOG)
            and done["gamesHash"] == digest(folder/"games.json")
            and meta["TI"] == 12 and meta["TF"] == 32 and meta["N"] == raw["N"]
            and meta["K"] == raw["K"], "Incompatible trajectory")
    matches = checked(raw["games"], party, plan["seed"], plan["count"])

    def load(name, dtype, n):
        a = np.memmap(folder/name, mode="r", dtype=dtype)
        require(a.size == n, "Invalid size for "+name)
        return a

    n = meta["N"]
    ti = load("ti.i16","<i2",12*meta["T"]).reshape(-1,12)
    tf = load("tf.f16","<f2",32*meta["T"]).reshape(-1,32)
    lengths = load("tn.u8","u1",n)
    counts = load("kc.i32","<i4",n)
    selected = load("a.i16","<i2",n)
    rounds = load("round.i16","<i2",n)
    types = load("ct.u8","u1",meta["K"])
    require((lengths>0).all() and lengths.sum()==len(ti) and counts.sum()==len(types)
            and ((selected>=0)&(selected<counts)).all(), "Invalid token or action range")
    offsets = np.r_[0,lengths.cumsum(dtype=np.int64)]
    actions = types[counts.cumsum(dtype=np.int64)-counts+selected]
    rows = {}
    for seat,sid in enumerate(PARTIES[party]):
        if not sid:
            continue
        style = catalog[sid]
        code = bonds.index(style["main"])+1
        mask = np.zeros(65536, dtype=np.int64)
        for ident,name in lookup.items():
            if name in style["core"]:
                mask[ident] = 1 << style["core"].index(name)
        for seed,match in matches.items():
            game = match[seat]
            a = game["start"]
            ends = np.flatnonzero(rounds[a:a+game["n"]]==14)
            if not len(ends):
                continue
            b = a+int(ends[-1])+1
            lo,hi = offsets[a],offsets[b]
            token = ti[lo:hi]
            starts = offsets[a:b]-lo
            bond = (token[:,0]==3)&(token[:,1]==code)
            require(np.all(np.add.reduceat(bond,starts)==1), "Missing or duplicate main bond")
            active = tf[lo:hi,1][bond]
            require(np.isin(active,[0,1]).all(), "Invalid activation")
            on = (token[:,0]==1)&(token[:,11]==1)
            bits = np.bitwise_or.reduceat(np.where(on,mask[token[:,1]],0),starts)
            history = [dict(step=a+i, round=int(rounds[a+i]), action=int(actions[a+i]),
                            joint=bool(active[i]) and int(bit).bit_count()>=2)
                       for i,bit in enumerate(bits) if rounds[a+i]>=1]
            events = transitions(history)
            rows[seed,sid] = dict(ever=any(h["joint"] for h in history),
                                  end=history[-1]["joint"], events=events)
    return matches, rows, layout_failures(matches,done["stats"]["gen"])


def review(root, *, delayed=False):
    arms = campaign_arms(delayed)
    import numpy as np

    catalog = styles()
    lookup = core_ids(catalog)
    bonds = read(VOCAB)["bonds"]
    by_arm = {k:{} for k in arms}
    games = {k:{} for k in arms}
    fallbacks = {}
    seen = set()
    for party in PARTIES:
        tests = {}
        for arm in arms:
            tests[arm],rows,fallback = scan(root,party,arm,catalog,lookup,bonds,np)
            games[arm].update(outcomes(tests[arm]))
            by_arm[arm].update(rows)
            if fallback:
                fallbacks[party+"/"+arm] = fallback
        train = read(root/party/"train"/"plan.json")
        seen = validate_splits(range(train["seed"],train["seed"]+train["count"]), tests, seen, delayed=delayed)
    common = sorted(set.intersection(*(set(rows) for rows in by_arm.values())))
    reports = {}
    for arm, rows in by_arm.items():
        events = [dict(seed=seed,style=sid,**event) for seed,sid in common
                  for event in rows[seed,sid]["events"]]
        failures = [event for event in events if not event["recovered"]]
        ever = sum(rows[k]["ever"] for k in common)
        end = sum(rows[k]["end"] for k in common)
        require(ever==end+len(failures), "Loss count mismatch")
        reports[arm] = dict(ever=ever,end=end,transitions=len(events),
                            lossByAction=Counter(x["action"] for x in failures),
                            lossByRound=Counter(x["round"] for x in failures), failures=failures,
                            recovered=[event for event in events if event["recovered"]])
        print(arm, len(common), {k:v for k,v in reports[arm].items() if k not in ("failures","recovered")})
    excluded = {event["seed"] for events in fallbacks.values() for event in events}
    clean = {k:{s:v for s,v in group.items() if s not in excluded} for k,group in games.items()}
    sensitivity = {k:compare(clean[k],clean[arms[-1]]) for k in arms[:-1] if clean[k]}
    report = dict(offline=True, deviceInputs=0, deployed=False, verifiedLive=False,
                  allLayoutsApplied=not fallbacks, excludingFallbackSeeds=sensitivity,
                  pairedSeats=len(common), placementFallbacks=fallbacks, arms=reports)
    (root/"retention.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--delayed",action="store_true")
    review(**vars(cli.parse_args()))
