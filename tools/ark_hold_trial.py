"""Run the four matched retention strategies on the *training* sale cases.

One process per seed and arm guarantees that a protection never crosses games.
The pinned selection used only pre-sale observations. These games cannot be
counted as a separate match benchmark or used as on-policy training samples.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_branch as branch
from alpha040_lineups import ENGINE, digest, read, require, styles
from alpha040_ppo import core_ids
from ark_hold_build import build
import ark_pair_audit as audit

SELECTION = "1ea6a090cb41053a6db96f2262d6f4514a085fbece5d3c44ad1deab6d026e5b0"
ARMS = ("observe", "once", "hold", "pivot")


def schedule(cfg, selected):
    seeds = [r["seed"] for r in selected if r["tag"] == "nonSale"]
    require(len(seeds) == 74 and seeds == sorted(set(seeds)), "Changed training set")
    rows = []
    for seed in seeds:
        i = (seed-cfg["start"])//cfg["size"]
        require(type(seed) is int and i in cfg["trainBlocks"] and i not in cfg["validBlocks"],
                "Not a training opening")
        rows.append(dict(seed=seed, block=i, cohort=cfg["cohorts"][i]))
    return rows


def settings(source, group):
    folder = source / f"block{group['block']}"
    require(digest(folder/"base") == audit.BASE_MODEL, "Unexpected teacher")
    env = branch.setting(folder, "base", group["seed"])
    require(env["ECON_COOP_BANDS"] == branch.ref.COHORTS[group["cohort"]], "Wrong roster")
    return env


def freeze(source, selection, engine):
    cfg, _ = audit.split_plan(source/"config.json", audit.COHORT_FIRST, audit.COHORT_CONFIG)
    require(digest(selection) == SELECTION, "Changed selection")
    groups = schedule(cfg, read(selection)["selected"])
    for i in cfg["trainBlocks"]:
        settings(source, next(g for g in groups if g["block"] == i))
    style = styles()["court"]
    lookup = core_ids({"court":style})
    ids = {str(code):style["core"].index(name)+1 for code, name in lookup.items()}
    ref = branch.ref
    for name in ref.EXPECTED:
        ref.read_verified((ref.SOURCE if name.endswith(".py") else ref.WEIGHTS.parent)/name)
    return dict(offline=True, trainingOnly=True, deviceInputs=0, deployed=False, verifiedLive=False,
                onPolicy=False, config=audit.COHORT_CONFIG, selection=SELECTION, engine=digest(engine),
                runner=digest(Path(__file__)), original=digest(ENGINE), model=audit.BASE_MODEL,
                names=style["core"], ids=ids, groups=groups, arms=list(ARMS))


def invocation(engine, source, folder, trial, group, arm):
    env = settings(source, group)
    env.update(ARK_HOLD_PLAN=json.dumps(dict(mode=arm, ids=trial["ids"]), sort_keys=True),
               SH_PREP_DUMP=str(folder / "boards.jsonl"))
    args = [str(engine), str(folder), "policy", "1", str(group["seed"]), str(branch.ref.WEIGHTS), "1", "1"]
    return dict(args=args, settings=env, models=branch.ref.EXPECTED, engine=trial["engine"])


def collect(source, selection, root, jobs):
    engine = build(verify=True)
    trial = freeze(source, selection, engine)
    root.mkdir(parents=True, exist_ok=False)
    branch.save(root/"frozen.json", trial)
    print("Frozen", digest(root/"frozen.json"), flush=True)
    clean = {k:v for k,v in os.environ.items() if not k.upper().startswith(
        ("SH_", "ECON_", "SP_", "UPEVAL_", "ARK_"))}
    start = time.monotonic()

    def single(pair):
        group, arm = pair
        folder = root / str(group["seed"]) / arm
        spec = invocation(engine, source, folder, trial, group, arm)
        folder.mkdir(parents=True, exist_ok=False)
        branch.save(folder/"plan.json", spec)
        with (folder/"engine.log").open("xb") as log:
            subprocess.run(spec["args"], cwd=ENGINE.parents[3], env={**clean, **spec["settings"]},
                           stdout=log, stderr=subprocess.STDOUT, check=True, timeout=180)
        audit.check_log(folder, 1)
        require((folder/"boards.jsonl").stat().st_size > 0, "No boards")
        return group["seed"], arm

    cases = [(g, arm) for g in trial["groups"] for arm in ARMS]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for count, (seed, arm) in enumerate(pool.map(single, cases), 1):
            if count % 16 == 0 or count in (4, len(cases)):
                print("Collected", count, len(cases), seed, arm, round(time.monotonic()-start,2), flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    for k in ("source", "selection", "output"):
        parser.add_argument(k, type=Path)
    parser.add_argument("--jobs", type=int, default=4, choices=range(1,7))
    args = parser.parse_args()
    collect(args.source.resolve(), args.selection.resolve(), args.output.resolve(), args.jobs)
