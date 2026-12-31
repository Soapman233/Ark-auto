"""Compare four offline arms without counting teammates as independent games."""
import argparse
import json
from math import comb
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_explore import NAMES
from alpha040_explore_report import campaign_arms, validate_splits
from alpha040_lineup_report import outcomes, compare
from alpha040_lineups import PARTIES, read, require, digest, styles
from alpha040_retention import scan, core_ids, VOCAB


def paired(before, after):
    """Two-sided exact sign test on discordant pairs. No adjustment for selection."""
    require(before and before.keys() == after.keys(), "Different openings")
    require(all(type(x) is bool for data in (before,after) for x in data.values()),"Expected booleans")
    gains = sum(after[k] and not v for k,v in before.items())
    losses = sum(v and not after[k] for k,v in before.items())
    n = gains+losses
    tail = sum(comb(n,k) for k in range(min(gains,losses)+1))
    return dict(pairs=len(before),before=sum(before.values()),after=sum(after.values()),
                gains=gains,losses=losses,pTwoSided=min(1.,2*tail/(1<<n)))


def lineup(rows, sid, support):
    """Pair only seats observed in round 14 in every arm. Report their missing denominator."""
    require(set(rows) == set(campaign_arms(True)) and len(support)==len(NAMES)
            and all(type(v) is int and v>=0 for v in support),"Incomplete experiment")
    matched = sorted(k for k in set.intersection(*(set(v) for v in rows.values())) if k[1]==sid)
    results = dict(support=dict(zip(NAMES,support)),pairedSeats=len(matched),
                   noTrainingSignal=[name for name,n in zip(NAMES,support) if not n])
    results["visible"] = {arm:sum(key[1]==sid for key in data) for arm,data in rows.items()}
    if not matched:
        return results
    signals = {arm:{key:v[key]["end"] for key in matched} for arm,v in rows.items()}
    results["end14"] = {arm:sum(s.values()) for arm,s in signals.items()}
    results["changes"] = {a+"-"+b:paired(signals[a],signals[b]) for a,b in
                          (("base","trial"),("base","credit"),("trial","credit"))}
    return results


def review(root):
    import numpy as np
    catalog = styles()
    lookup, bonds = core_ids(catalog),read(VOCAB)["bonds"]
    arms = campaign_arms(True)
    result, retention = read(root/"result.json"),read(root/"retention.json")
    require(result["reproducible"] is True and all(d["offline"] is True and d["deviceInputs"]==0
            and d["deployed"] is False and d["verifiedLive"] is False for d in (result,retention)),
            "Expected a finished offline replay")
    games, rows = ({a:{} for a in arms} for _ in range(2))
    seen, supports, excluded = set(),{},set()
    for party, seats in PARTIES.items():
        train = read(root/party/"train/plan.json")
        summary = result["groups"][party]
        require(train["count"] == summary["nTrain"] and list(seats) == train["styles"],
                "Unexpected training assignment")
        expected = {sid for sid in seats if sid}
        require(set(summary["support"]) == expected, "Missing support metadata")
        supports.update(summary["support"])
        tests = {}
        for arm in arms:
            matches,by_seat,fallback = scan(root,party,arm,catalog,lookup,bonds,np)
            tests[arm] = outcomes(matches)
            excluded.update(r["seed"] for r in fallback)
            rows[arm].update(by_seat)
            games[arm].update(tests[arm])
        seen = validate_splits(range(train["seed"],train["seed"]+train["count"]),tests,seen,delayed=True)
    require(len(seen)==result["totalUniqueSeeds"],"Unexpected seed count")
    breakdown = {sid:lineup(rows,sid,supports[sid]) for sid in catalog}
    require(sum(d["pairedSeats"] for d in breakdown.values())==retention["pairedSeats"],
            "Different paired roster")
    for arm in arms:
        require(sum(d.get("end14",{}).get(arm,0) for d in breakdown.values())==
                retention["arms"][arm]["end"],"Different final field")
    comparisons = {}
    for a,b in (("base","trial"),("base","credit"),("trial","credit")):
        key = a+"-"+b
        require(compare(games[a],games[b])==result["comparisons"][key],"Team outcome mismatch")
        def values(arm,i):
            return {s:v[i] for s,v in games[arm].items()}
        comparisons[key] = {name:paired(values(a,i),values(b,i))
                            for i,name in enumerate(("main","entry","cleared"))}
    return dict(offline=True,verifiedLive=False,deployed=False,deviceInputs=0,
                source={k:digest(root/k) for k in ("result.json","retention.json")},
                fallbackSeeds=sorted(excluded),team=comparisons,lineups=breakdown)


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    args = cli.parse_args()
    print(json.dumps(review(args.root),indent=2,allow_nan=False))
