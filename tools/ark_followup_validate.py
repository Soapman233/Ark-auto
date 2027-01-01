"""Paired whole games on fresh seeds, with a frozen first-sale selector.

Play the control, extract only its initial decision state, persist the choice,
then rerun from the opening with the selected policy. Never search outcomes
for the best alternative. Reconstruct both paths from raw engine evidence.
"""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from math import comb
import json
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
import ark_followup_labels as labels
import ark_followup_value as value

FIRST, PER_ROSTER = 124910000, 20
MODEL = "5ae23ce01b9223066e2149460b97e6c30fd445970f90e4442e81bd4dfdcca64c"


def schedule(cfg):
    blocks = cfg["validBlocks"]
    require(blocks==list(range(10,15)) and [cfg["cohorts"][i] for i in blocks]==list(value.COHORTS),
            "Changed roster order")
    rows = [dict(seed=FIRST+n*PER_ROSTER+j, block=i, cohort=cfg["cohorts"][i])
            for n,i in enumerate(blocks) for j in range(PER_ROSTER)]
    excluded = cfg["reserved"]+[[audit.ARCHIVE_FIRST,128],[cfg["start"],cfg["size"]*cfg["blocks"]]]
    require(all(start+size<=FIRST or start>=FIRST+len(rows) for start,size in excluded),
            "Overlap with previous experiments")
    return rows


def freeze(source, selection, model, engine):
    require(digest(model)==MODEL and read(model)["labeler"]==digest(Path(labels.__file__)),
            "Unexpected model or training targets")
    cfg, _ = audit.split_plan(source/"config.json", audit.COHORT_FIRST, audit.COHORT_CONFIG)
    plan = trial.freeze(source, selection, engine)
    return dict(plan, trainingOnly=False, validationOnly=True, groups=schedule(cfg), selector=MODEL,
                arms=["observe","learned"], primary="hcl", validator=digest(Path(__file__)),
                files={m.__name__:digest(Path(m.__file__)) for m in (audit,check,value,value.prior,labels,branch)})


def layout_fallbacks(folder):
    """Always run the strict check for scored games. Quarantine either side of a fallback."""
    lines = (folder/"engine.log").read_bytes().splitlines()
    s = json.loads(lines[-1])
    gen = s["gen"]
    n = gen["fallback"]
    require(type(n) is int and n>=0, "Bad layout counter")
    if not n:
        audit.check_log(folder,1)
    else:
        sizes = read(folder/"tok.json")
        require(s["out"]==str(folder) and s["mode"]=="policy" and s["games"]==4 and not s["errors"]
                and (s["N"],s["K"])==(sizes["N"],sizes["K"]) and not gen["errors"]
                and gen["applied"]>0 and gen["applied"]+n==gen["picks"]
                and not any(t.startswith(b"ARK_BRANCH ") for t in lines), "Invalid fallback log")
    return n


def settings(engine, source, folder, plan, group, arm):
    # Obtain the verified weights and roster of a known template block.
    # Its only seed-dependent argument is replaced before engine launch.
    template = dict(group, seed=audit.COHORT_FIRST+16*group["block"])
    spec = trial.invocation(engine, source, folder, plan, template, arm)
    require(spec["args"][4]==str(template["seed"]), "Unexpected engine interface")
    spec["args"][4] = str(group["seed"])
    return spec


def play(folder, spec, collect, clean):
    if collect:
        folder.mkdir(parents=True, exist_ok=False)
        branch.save(folder/"plan.json",spec)
        with (folder/"engine.log").open("xb") as stream:
            subprocess.run(spec["args"], cwd=trial.ENGINE.parents[3], env={**clean, **spec["settings"]},
                           stdout=stream, stderr=subprocess.STDOUT, check=True, timeout=180)
    audit.match(read(folder/"plan.json"), spec, "Unexpected launch parameters")
    return layout_fallbacks(folder)


def game_states(games):
    """Independent executions have different solver timings, even for identical plans."""
    states = deepcopy(games)
    for g in states:
        for name in ("lc","sw"):
            for sample in g["real"].get(name,()):
                sample.pop("ms", None)
    return states


def compare(base, replay, choice):
    old, trace, origin, _, steps, _ = base
    run, line, first, hits, current, _ = replay
    require(first==origin, "Different first sale")
    if choice=="observe":
        require(trace==line and steps==current, "Unexplained control drift")
        audit.match(game_states(old.games),game_states(run.games),"Unexpected control game state")
        return
    require(first and choice in value.ARMS, "Intervention without a sale")
    j = first["step"]
    require(trace[:j]==line[:j] and line[j]==dict(trace[j], action=line[j]["action"])
            and line[j]["action"]!=trace[j]["action"]
            and any(h["reason"]=="protect" and h["step"]==j for h in hits), "Wrong intervention")
    audit.match({k:v for k,v in steps[j][0].items() if k!="act"},
                {k:v for k,v in current[j][0].items() if k!="act"}, "First hand or funds changed")

def paired(group, source, root, engine, plan, model, book, collect, clean, np):
    seed = group["seed"]
    directory = root/str(seed)
    outcomes, details, fallbacks = {}, {}, {}
    for name in plan["arms"]:
        arm = "observe" if name=="observe" else decision["arm"]
        folder = directory/name
        fallbacks[name] = play(folder,settings(engine,source,folder,plan,group,arm),collect,clean)
        events = check.verify_events(folder,plan,arm,seed,np,allow_empty=True)
        run, line, first, hits, steps, finish = events
        seats, outcome = branch.team(run.games,seed)
        game, = [g for g in seats if g["band"]=="band_bonus"]
        state = check.context(run, game, first, steps[first["step"]][0], hits) if first else None
        if name=="observe":
            control, peers, before = events, seats, state
            decision = value.choose(model,state)
            if collect:
                branch.save(directory/"choice.json",decision)
            audit.match(read(directory/"choice.json"),decision,"Changed decision")
        else:
            compare(control,events,arm)
            audit.match(before,state,"Changed inputs")
            if first:
                audit.check_peers(control[0],run,peers,seats,first["rnd"])
        labels.verify_boards(folder,seed,finish)
        outcomes[name] = outcome
        if first:
            info = check.metrics(folder,plan,seed,events)
            require(not info["failedOverrides"] and not info["blockedPendingEnd"]
                    and not info["overflowSwitch"], "Unsafe change")
            buys = labels.purchases(run,game,steps,first)
            if name=="observe":
                reference = labels.reference_purchase(first,steps,buys,
                    lambda j:labels.shop(run,game["start"]+j),book)
            history = labels.ordered(first,steps,finish)
            targets = labels.labels(history,first,buys,book,reference)["targets"]
            details[name] = dict(info,targets=targets)
        else:
            check.summarize(folder)
            reference = None
    return dict(seed=seed,cohort=group["cohort"],choice=decision,details=details,reference=reference,
                outcome=outcomes, layoutFallbacks=fallbacks)


def score(rows):
    scores = {}
    for k in ("win","hid","hcl"):
        pairs = [(r["outcome"]["observe"][k],r["outcome"]["learned"][k]) for r in rows]
        plus, minus = pairs.count((False,True)), pairs.count((True,False))
        n = plus+minus
        p = min(1.,2*sum(comb(n,i) for i in range(min(plus,minus)+1))/2**n)
        scores[k] = dict(observe=sum(a for a,b in pairs),learned=sum(b for a,b in pairs),
                         gained=plus,lost=minus,pairedTwoSided=p)
    return dict(scores=scores,choices=dict(Counter(r["choice"]["reason"] for r in rows)))


def run(source, selection, model, root, output, jobs, pin):
    import numpy as np
    engine = trial.build(verify=True)
    plan = freeze(source,selection,model,engine)
    collect = pin is None
    require(not output.exists(), "Choose a new result file")
    if collect:
        root.mkdir(parents=True,exist_ok=False)
        branch.save(root/"frozen.json",plan)
        pin = digest(root/"frozen.json")
    require(digest(root/"frozen.json")==pin, "Changed plan")
    audit.match(read(root/"frozen.json"),plan,"Changed validation configuration")
    print("Frozen",pin,flush=True)
    clean = {k:v for k,v in os.environ.items() if not k.upper().startswith(
        ("SH_", "ECON_", "SP_", "UPEVAL_", "ARK_"))}
    book, net = labels.catalog(), read(model)
    def execute(g):
        return paired(g,source,root,engine,plan,net,book,collect,clean,np)
    rows = []
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for r in pool.map(execute,plan["groups"]):
            rows.append(r)
            if len(rows)%10==0:
                print("Pairs",len(rows),flush=True)
    audit.match(plan,freeze(source,selection,model,engine),"Changed during collection")
    qualified = [r for r in rows if not any(r["layoutFallbacks"].values())]
    totals = dict(score(qualified),qualified=len(qualified),allScheduled=score(rows),
                  quarantined=[r["seed"] for r in rows if any(r["layoutFallbacks"].values())])
    branch.save(output,dict(plan=pin,model=MODEL,offline=True,validationOnly=True,verifiedLive=False,
                            deviceInputs=0,deployed=False,rows=rows,**totals))
    print(totals)


if __name__=="__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("source","selection","model","root","output"):
        cli.add_argument(name,type=Path)
    cli.add_argument("--jobs",type=int,choices=range(1,7),default=4)
    cli.add_argument("--pin",help="Read existing traces without running the simulator")
    args = cli.parse_args()
    run(*(p.resolve() for p in (args.source,args.selection,args.model,args.root,args.output)),
        args.jobs,args.pin)
