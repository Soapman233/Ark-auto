"""Score the predeclared two-arm confirmation trial. Never promote or deploy from this CLI."""
from argparse import ArgumentParser
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alpha040_rollout as ref
import ark_pair_confirm as trial
import ark_pair_score as score
from alpha040_branch import save
from alpha040_lineups import digest, read, require, styles
from ark_pair_audit import match


def verify_plan(root, first, pin):
    path = root / "frozen.json"
    require(digest(path) == pin, "Unrecognized trial plan")
    plan = read(path)
    expected = dict(version=1, offline=True, deviceInputs=0, deployed=False, verifiedLive=False,
                    learner="band_bonus", reference="full", selection=trial.DEV, primary="hcl",
                    **trial.inputs(), greedy=True,
                    models=dict(full=ref.EXPECTED[ref.WEIGHTS.name], candidate=trial.STUDENT),
                    rosters=ref.COHORTS, blocks=trial.schedule(first, ()), rules=trial.CRITERIA,
                    dumpBoard=True)
    match(plan, expected, "Trial inputs, rules or schedule changed")
    require(digest(root / "candidate") == trial.STUDENT, "Challenger changed")
    for b in plan["blocks"]:
        for arm in trial.ARMS:
            folder = root / b["id"] / arm
            require(all((folder / p).is_file() and (folder / p).stat().st_size
                        for p in ("plan.json", "games.json", "boards.jsonl")), "Incomplete trial")
    return plan


def decide(result):
    """This test applies only to the aggregate in the frozen trial."""
    require(result["matches"] == 2 * len(ref.COHORTS) * trial.SIZE
            and result["student"] == trial.STUDENT and result["greedy"] is True,
            "Expected complete trial for pinned challenger")
    main, hidden = (result["scores"][k] for k in ("win", "hcl"))
    interval = hidden["bootstrap95"]
    gates = dict(positiveLower=interval is not None and interval[0] > 0,
                 pairedExact=hidden["exactTwoSided"] < trial.CRITERIA["pairedExactBelow"],
                 mainNonRegression=main["candidate"] >= main["base"])
    return dict(gates=gates, passed=all(gates.values()))


def run(root, output, first, pin, device):
    require(not output.exists(), "Choose a new output")
    plan = verify_plan(root, first, pin)
    import numpy as np
    import torch
    court = styles()["court"]
    lookup = score.core_ids({"court": court})
    bond = read(score.VOCAB)["bonds"].index(court["main"]) + 1
    teacher = ref.reference_model(device, torch, np)
    nets = dict(full=teacher, candidate=score.restore(root / "candidate", teacher, np, torch))
    rows = [score.block(root, g, plan, nets, np, torch, device, lookup, bond, arms=trial.ARMS)
            for g in plan["blocks"]]
    result = score.summary(plan, rows, "full")
    decision = decide(result)
    by_roster = {}
    for name in ref.COHORTS:
        groups = [g for g in plan["blocks"] if g["cohort"] == name]
        roster = [r for r in rows if r["cohort"] == name]
        by_roster[name] = score.summary(dict(plan, blocks=groups), roster, "full")
    verify_plan(root, first, pin)
    save(output, dict(plan=pin, primary=plan["primary"], rules=trial.CRITERIA, decision=decision,
                      against=dict(full=result), byRoster=by_roster, blocks=rows, offline=True,
                      verifiedLive=False, deviceInputs=0, deployed=False))
    print(result["scores"]["hcl"], decision)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--first", type=int, required=True)
    parser.add_argument("--pin", required=True)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    run(args.root.resolve(), args.output.resolve(), args.first, args.pin, args.device)
