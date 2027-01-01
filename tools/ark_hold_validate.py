"""Replay the 80 diagnostic openings with two matched policies and a frozen selector.

Both branches run for every opening, including the ones with no eligible sale.
The selector's inputs stop at the first sale, before either outcome is scored.
This development split does not qualify as a new full-AlphaArk benchmark.
"""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_branch as branch
from alpha040_lineups import digest, read, require
import ark_pair_audit as audit
import ark_hold_trial as trial
import ark_hold_audit as check
import ark_hold_value as value

MODEL = "c817f272569df87aae8cbdf1fb361045c63b17c7f94e84697c97947291c0161c"
ARMS = ("observe", "pivot")


def schedule(cfg):
    valid = set(cfg["validBlocks"])
    require(valid == set(range(10,15)) and not valid.intersection(cfg["trainBlocks"])
            and cfg["size"]==16 and cfg["start"]==audit.COHORT_FIRST, "Changed validation split")
    return [dict(seed=cfg["start"]+i*16+j, block=i, cohort=cfg["cohorts"][i])
            for i in sorted(valid) for j in range(16)]


def freeze(source, selection, model, engine):
    require(digest(model)==MODEL, "Unpinned selector")
    cfg, _ = audit.split_plan(source/"config.json", audit.COHORT_FIRST, audit.COHORT_CONFIG)
    plan = trial.freeze(source, selection, engine)
    groups = schedule(cfg)
    require(not set(g["seed"] for g in groups).intersection(g["seed"] for g in plan["groups"]),
            "Reused training openings")
    return dict(plan, groups=groups, arms=list(ARMS), selector=MODEL, trainingOnly=False,
                validationOnly=True, primary="hcl", validator=digest(Path(__file__)),
                algorithm=digest(Path(value.__file__)), audit=digest(Path(check.__file__)))


def launch(source, selection, model, root, jobs):
    engine = trial.build(verify=True)
    plan = freeze(source, selection, model, engine)
    root.mkdir(parents=True, exist_ok=False)
    branch.save(root/"frozen.json", plan)
    print("Frozen",digest(root/"frozen.json"),flush=True)
    clean = {k:v for k,v in os.environ.items() if not k.upper().startswith(
        ("SH_", "ECON_", "SP_", "UPEVAL_", "ARK_"))}

    def execute(pair):
        group, arm = pair
        folder = root/str(group["seed"])/arm
        spec = trial.invocation(engine, source, folder, plan, group, arm)
        folder.mkdir(parents=True, exist_ok=False)
        branch.save(folder/"plan.json",spec)
        with (folder/"engine.log").open("xb") as stream:
            subprocess.run(spec["args"], cwd=trial.ENGINE.parents[3], env={**clean, **spec["settings"]},
                           stdout=stream, stderr=subprocess.STDOUT, check=True, timeout=180)
        audit.check_log(folder, 1)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for n, _ in enumerate(pool.map(execute, [(g,a) for g in plan["groups"] for a in ARMS]), 1):
            if n%16==0:
                print("Collected",n,flush=True)


def verify(source, selection, model, root, output, pin):
    import numpy as np
    require(pin and digest(root/"frozen.json")==pin and not output.exists(), "Wrong plan or output")
    plan, net = read(root/"frozen.json"), read(model)
    engine = trial.build(verify=True)
    audit.match(plan,freeze(source,selection,model,engine),"Validation plan changed")
    rows = []
    for group in plan["groups"]:
        seed = group["seed"]
        data, info = {}, {}
        for tag in ARMS:
            folder = root/str(seed)/tag
            audit.match(read(folder/"plan.json"), trial.invocation(engine,source,folder,plan,group,tag),
                        "Wrong arm settings")
            audit.check_log(folder,1)
            events = check.verify_events(folder, plan, tag, seed, np, allow_empty=True)
            run, line, first, hits, steps, end = events
            peers = branch.team(run.games, seed)[0]
            if tag == "observe":
                check.compare_control(source / f"block{group['block']}" / "base-run",run,seed,np)
                original, previous, base, focus = run, peers, line, first
                decision = dict(arm="observe", reason="no-sale")
                if first:
                    game = next(g for g in peers if g["band"]=="band_bonus")
                    context = check.context(run, game, first, steps[first["step"]][0], hits)
                    decision = value.choose(net, context)
            else:
                require(first==focus, "Changed first eligible sale")
                if focus:
                    j = focus["step"]
                    require(base[:j]==line[:j] and line[j]==dict(base[j],action=line[j]["action"]),
                            "Pre-action drift")
                    audit.check_peers(original,run,previous,peers,focus["rnd"])
                if all(r["reason"]!="protect" for r in hits):
                    require(line==base and branch.team(run.games,seed)[1]==data["observe"], "Unexplained drift")
            if first:
                record = check.metrics(folder, plan, seed, events)
                require(not record["failedOverrides"] and not record["overflowSwitch"]
                        and not record["blockedPendingEnd"], "Unsafe override")
                info[tag] = record
                if tag=="pivot":
                    audit.match(context,record["context"],"Changed state")
                    require(bool(record["blocked"])==value.eligible(context), "Eligibility drift")
            else:
                check.summarize(folder)
            data[tag] = branch.team(run.games,seed)[1]
        data["learned"] = data[decision["arm"]]
        rows.append(dict(seed=seed, cohort=group["cohort"], selection=decision, outcome=data, info=info))
    hist = dict(Counter(r["selection"]["reason"] for r in rows))
    scores = {arm:{k:sum(r["outcome"][arm][k] for r in rows) for k in ("win","hid","hcl")}
              for arm in (*ARMS,"learned")}
    save = dict(plan=pin, model=MODEL, offline=True, deviceInputs=0, validationOnly=True, deployed=False,
                verifiedLive=False, reasons=hist, scores=scores, rows=rows)
    branch.save(output,save)
    print(hist, scores)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for k in ("source","selection","model","root"):
        cli.add_argument(k, type=Path)
    cli.add_argument("--jobs", type=int, default=4, choices=range(1,7))
    cli.add_argument("--output", type=Path)
    cli.add_argument("--pin")
    args = cli.parse_args()
    folders = [p.resolve() for p in (args.source,args.selection,args.model,args.root)]
    if args.output:
        verify(*folders,args.output.resolve(),args.pin)
    else:
        require(not args.pin, "Expected a report path")
        launch(*folders,args.jobs)
