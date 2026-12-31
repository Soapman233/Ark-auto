"""Replay held-out disagreements with every subset of delayed-credit seats.

These post-hoc diagnostics are not independent holdout games. No weights are
updated here. Both unmixed endpoints must reproduce the original trajectories.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from alpha040_explore import KEY, profiles, verified
from alpha040_explore_parity import without_durations
from alpha040_lineups import PARTIES, CATALOG, CONFIG, checked, digest, launch, read, require, settings
from alpha040_lineup_report import outcomes


def effects(seats, results):
    """Compare each seat while holding every possible assignment of teammates fixed."""
    require(len(seats)==len(set(seats)) and 1<=len(seats)<=4
            and set(results)==set(range(1<<len(seats))) and all(type(v) is bool for v in results.values()),
            "Incomplete seat comparison")
    report = {}
    for i,sid in enumerate(seats):
        bit = 1<<i
        toggles = [(a,a|bit) for a in sorted(results) if not a&bit]
        report[sid] = dict(contexts=len(toggles),
                           gains=[a for a,b in toggles if results[b] and not results[a]],
                           losses=[a for a,b in toggles if results[a] and not results[b]])
    return report


def match_endpoint(src,target,seed):
    old = [v for v in read(src/"games.json")["games"] if v["seed"]==seed]
    new = read(target/"games.json")
    require(len(old)==4,"Missing archived match")
    start, first = old[0]["start"],old[0]["kstart"]
    for g in old:
        g["start"] -= start
        g["kstart"] -= first
    require(without_durations(old)==without_durations(new["games"]),"Endpoint changed")
    for file, offset, n, size in (("a.i16",start,new["N"],2),("logp.f32",start,new["N"],4),
                                  ("ct.u8",first,new["K"],1),("lg.f32",first,new["K"],4)):
        with (src/file).open("rb") as f:
            f.seek(offset*size)
            data = f.read(n*size)
        require(len(data)==n*size and data==(target/file).read_bytes(),"Diverged on "+file)


def replay(root, output, seed, workers):
    report = read(root/"result.json")
    diff = report["comparisons"]["trial-credit"]["clear"]
    require(report["reproducible"] is True and report["offline"] is True and report["deviceInputs"]==0
            and seed in diff["gains"]+diff["losses"], "Expected a held-out hidden-battle disagreement")
    plans = {party:read(root/party/"trial/plan.json") for party in PARTIES}
    matches = [k for k,p in plans.items() if p["seed"]<=seed<p["seed"]+p["count"]]
    require(len(matches)==1,"Ambiguous source")
    party = matches[0]
    folder,engine = root/party,verified()
    seats = list(filter(None,PARTIES[party]))
    env = settings(party, True)
    def config(weights):
        return {**env,KEY:json.dumps(profiles(party,weights),sort_keys=True,separators=(",",":"))}
    full = (1<<len(seats))-1
    endpoints = {0:"trial",full:"credit"}
    params = {}
    for mask,arm in endpoints.items():
        source = folder/arm
        policy = read(folder/("credit-policy.json" if mask else "policy.json"))
        plan = read(source/"plan.json")
        require(plan["engine"]==policy["engine"]==digest(engine) and plan["catalog"]==digest(CATALOG)
                and plan["config"]==digest(CONFIG) and plan["phase"]==arm and plan["party"]==party
                and plan["seed"]==plans[party]["seed"] and plan["count"]==plans[party]["count"]
                and policy["training"]==digest(folder/"train/games.json")
                and read(source/"completed.json")["gamesHash"]==digest(source/"games.json")
                and plan["settings"]==config(policy["weights"]), "Changed policy or source")
        params[mask] = policy["weights"]
    target = output/str(seed)
    target.mkdir(parents=True,exist_ok=False)

    def simulate(mask):
        weights = {sid:params[full if mask & (1<<i) else 0][sid] for i,sid in enumerate(seats)}
        out = target/str(mask)
        launch(engine,out,party,"mix",seed,1,1,config(weights),{})
        if mask in endpoints:
            match_endpoint(folder/endpoints[mask],out,seed)
        done = read(out/"completed.json")
        require(done["eligible"],"Cannot separate policy and placement fallback")
        run = checked(read(out/"games.json")["games"],party,seed,1)
        win,hidden,clear = outcomes(run)[seed]
        return mask,dict(main=win,entry=hidden,cleared=clear,hash=done["gamesHash"])

    with ThreadPoolExecutor(max_workers=workers) as pool:
        runs = dict(pool.map(simulate,range(full+1)))
    clear = {k:v["cleared"] for k,v in runs.items()}
    require(clear[0] != clear[full] and clear[full] == (seed in diff["gains"]), "Outcome mismatch")
    summary = dict(seed=seed,party=party,seats=seats,postHoc=True,offline=True,deviceInputs=0,
                   verifiedLive=False,deployed=False,runs=runs,effects=effects(seats,clear))
    (target/"effects.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf8")
    print(seed,summary["effects"],flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("output",type=Path)
    cli.add_argument("seeds",nargs="+",type=int)
    cli.add_argument("--workers",type=int,choices=(1,2,3,4),default=2)
    args = cli.parse_args()
    for s in args.seeds:
        replay(args.root.resolve(),args.output.resolve(),s,args.workers)
