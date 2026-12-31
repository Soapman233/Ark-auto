"""Four-seat campaign sampler for the local core-card policy adapter."""
from argparse import ArgumentParser
from pathlib import Path
import json
import math
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from alpha040_explore_build import verified
from alpha040_lineups import PARTIES, ENGINE, bands, digest, launch, read, require, schedule, settings, styles
from alpha040_ppo import core_ids

KEY = "ECON_ARK_EXPLORATION"
INITIAL = (-2.6, -2.1, .55, -4.0, .15)
NAMES = ("early_buy","late_buy","field","retain","swap")


def profiles(party, weights):
    catalog = styles()
    lookup = core_ids(catalog)
    result = {}
    require(set(weights)==set(filter(None,PARTIES[party])), "Wrong seat set")
    for sid, band in zip(PARTIES[party], bands(party)):
        if sid is None:
            continue
        targets = catalog[sid]["core"]
        ids = {i:targets.index(name)+1 for i,name in lookup.items() if name in targets}
        theta = weights[sid]
        require(len(ids)==len(targets)*2 and len(theta)==5 and theta[3] <= 0 and
                all(type(w) in (int,float) and math.isfinite(w) and -9 <= w <= 3 for w in theta),
                "Invalid exploration profile")
        result[band] = dict(ids=ids,theta=theta)
    return result


def initial(party):
    return {s:list(INITIAL) for s in PARTIES[party] if s}


def run(root, party, phase, first=103200000, training=24, holdout=16, jobs=2):
    train = phase=="train"
    start,count = schedule(party,"train" if train else "base",first,training,holdout)
    require(phase in ("train","base","guide","trial","credit","original"),"Unknown split")
    folder = root.resolve()/party
    engine = ENGINE if phase=="original" else verified()
    env = settings(party,True)
    if phase in ("train","guide","trial","credit"):
        weights = initial(party)
        if phase in ("trial","credit"):
            from alpha040_credit import signature
            policy = read(folder/("credit-policy.json" if phase=="credit" else "policy.json"))
            require(policy.get("credit")== (signature() if phase=="credit" else None),
                    "Mismatched reward function")
            plan = read(folder/"train/plan.json")
            require(policy["training"] == digest(folder/"train/games.json") and plan["seed"]+plan["count"]<=start
                    and plan["seed"]==schedule(party,"train",first,training,holdout)[0]
                    and plan["engine"]==digest(engine)==policy["engine"]
                    and policy["init"]==weights and plan["count"]==training, "Unmatched training split")
            weights=policy["weights"]
        env[KEY] = json.dumps(profiles(party,weights),sort_keys=True,separators=(",",":"))
    launch(engine,folder/phase,party,phase,start,count,jobs,env,{})


if __name__ == "__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("party",choices=PARTIES)
    parser.add_argument("phase",choices=["train","base","guide","trial","credit","original"])
    parser.add_argument("--first",type=int,default=103200000)
    parser.add_argument("--training",type=int,default=24)
    parser.add_argument("--holdout",type=int,default=16)
    parser.add_argument("--jobs",type=int,default=2)
    run(**vars(parser.parse_args()))
