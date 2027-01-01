"""Shadow the learned ranking only where a matching intervention was trained.

Uses neither winning labels nor future observations to select a switch.
The unmodified policy remains responsible for all other steps. No input.
"""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_rollout as ref
import ark_policy as policy
from alpha040_branch import save, setting, team
from alpha040_distill import missing
from alpha040_lineups import read, require, digest
from ark_action_pairs import feature_row, verify_cohort
from ark_pair_audit import BASE_MODEL, split_plan
from ark_pair_score import restore
from ark_policy_fit import dataset, fit


def guard(row, current, proposed, estimator):
    """Support an override of the baseline only for the exact tested pair."""
    require(type(current) is int and type(proposed) is int and min(current,proposed)>=0,
            "Invalid candidate index")
    if current == proposed:
        return "same"
    if row is None:
        return "outside"
    plan = row["plan"]
    state = row["state"]
    if (not 6 <= state["round"] <= 13 or not 0 <= state["gold"] <= 2
            or plan["round"] != state["round"]):
        return "outside"
    if ((current,proposed) != (plan["expected"],plan["alternative"])
            or max(current,proposed) >= plan["count"]):
        return "not-paired"
    if 2 in row["actions"]:
        return "sale-needs-review"
    estimate = policy.preference(estimator,state,row["actions"],row["gap"])
    if estimate["support"] < 3:
        return "sparse"
    if not estimate["switch"]:
        return "unstable"
    return "supported"


def check(root, ranker, estimator, output, first, pin, device):
    import numpy as np
    import torch
    cfg,legacy = split_plan(root/"config.json",first,pin)
    require(not legacy and "cohorts" in cfg and not output.exists(), "Expected a balanced collection")
    model = read(estimator/"policy.json")
    info = read(ranker/"training.json")
    rows,files = dataset(root,"train",True)
    seeds = {x["seed"] for x in rows}
    require(sorted(seeds)==info["seeds"] and info["config"]==digest(root/"config.json")
            and digest(ranker/"candidate")==info["candidate"] and info["base"]==BASE_MODEL
            and info["sources"]==files and model==dict(fit(rows),sources=files),
            "Unverified estimate, weights or labels")
    net = restore(ranker/"candidate",ref.reference_model(device,torch,np),np,torch)
    counts = Counter()
    switches = []
    checked = set()
    with torch.no_grad():
        for i in cfg["validBlocks"]:
            folder = root/f"block{i}"
            start = cfg["start"]+i*cfg["size"]
            setting(folder, "base", start)
            require(digest(folder/"base")==BASE_MODEL, "Wrong control")
            run,ids,own = ref.load_run(folder/"base-run",np)
            verify_cohort(cfg,i,folder,run.games)
            ref.verify_choices(run,ids,np)
            for seed in range(start,start+cfg["size"]):
                require(seed not in seeds and seed not in checked, "Duplicate or training opening")
                checked.add(seed)
                game = team(run.games,seed)[0][0]
                left = game["start"]
                index = np.arange(left,left+game["n"])
                index = index[run.kc[index]>1]
                require(own[index].all(), "Wrong seat")
                for j in range(0,len(index),48):
                    ix = index[j:j+48]
                    data,_,_ = ref.batch(run,ix,device,np,torch)
                    logits,_ = net(missing(data))
                    require(torch.isfinite(logits).all().item(), "Invalid ranks")
                    for k,new in zip(ix,logits.argmax(1).tolist()):
                        require(new < run.kc[k], "Padded action")
                        row = feature_row(run,int(k),int(k)-left)
                        counts["eligible"] += int(row is not None)
                        result = guard(row,int(run.a[k]),new,model)
                        counts[result] += 1
                        if result == "supported":
                            switches.append(dict(seed=seed,**row))
                    # These are original-trajectory diagnostics only. A different
                    # action would require a new rollout from its first switch.
    report = dict(offline=True,deployed=False,deviceInputs=0,independentBenchmark=False,
                  validationGames=len(checked),ranker=info["candidate"],estimate=digest(estimator/"policy.json"),
                  counts=dict(counts),affectedGames=len({x["seed"] for x in switches}),proposals=switches)
    save(output,report)
    print(report["validationGames"],report["affectedGames"],dict(counts))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    for name in ("root","ranker","estimator","output"):
        parser.add_argument(name,type=Path)
    parser.add_argument("--first",type=int,required=True)
    parser.add_argument("--config-sha256")
    parser.add_argument("--device",choices=("cpu","cuda"),default="cpu")
    args = parser.parse_args()
    check(args.root.resolve(),args.ranker,args.estimator,args.output,args.first,args.config_sha256,args.device)
