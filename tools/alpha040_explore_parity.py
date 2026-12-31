"""Replay contract for an unmodified sampler and adapter with all effects off."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from alpha040_lineups import checked, digest, read, require


def without_durations(obj):
    if isinstance(obj,dict):
        return {k:without_durations(v) for k,v in obj.items() if k != "ms"}
    if isinstance(obj,list):
        return [without_durations(x) for x in obj]
    return obj


def parity(folder):
    a,b=folder/"original",folder/"base"
    old,new=[read(d/"plan.json") for d in (a,b)]
    require(old["settings"] == new["settings"] and "ECON_ARK_EXPLORATION" not in new["settings"]
            and old["engine"] != new["engine"], "Not a clean pair")
    for key in ("party","seed","count","styles","catalog","config","policies"):
        require(old[key] == new[key],key)
    data=[]
    fingerprints=[]
    for d in (a,b):
        runs=read(d/"games.json")
        done=read(d/"completed.json")
        require(done["offline"] and done["deviceInputs"]==0 and done["eligible"]
                and done["gamesHash"]==digest(d/"games.json"), "Invalid sample")
        checked(runs["games"],old["party"],old["seed"],old["count"])
        data.append(without_durations(runs))
        fingerprints.append({f.name:digest(f) for f in sorted(d.iterdir())
                             if f.suffix in (".f16",".i32",".i16",".u8",".u16",".f32") or f.name=="tok.json"})
    require(data[0]==data[1],"Partial or changed game")
    require({"a.i16","cA.u16","ct.u8","logp.f32","lg.f32","ti.i16","tf.f16","round.i16"} <= set(fingerprints[0])
            and fingerprints[0]==fingerprints[1], "Actions or scores changed")
    return dict(matches=old["count"], seats=len(data[0]["games"]), decisions=data[0]["N"],
                candidates=data[0]["K"], original=old["engine"], sampler=new["engine"],
                hashes=fingerprints[0], offline=True, deviceInputs=0, verifiedLive=False)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    print(json.dumps(parity(parser.parse_args().folder),indent=2))
