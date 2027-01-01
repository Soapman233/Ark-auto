"""Audit R14 court cores after layout, independently from the paired win test."""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha040_branch import save
from alpha040_lineups import digest, read, require
from ark_confirm_score import trial, verify_plan
from ark_final_board import summarize


def totals(rows):
    present = [r for r in rows if r["core"] is not None]
    return dict(openings=len(rows), observed=len(present), missing=len(rows)-len(present),
                counts=dict(sorted(Counter(r["coreCount"] for r in present).items())),
                names=dict(Counter(name for r in present for name in r["core"])),
                atLeastTwo=sum(r["coreCount"] >= 2 for r in present),
                four=sum(r["coreCount"] == 4 for r in present),
                changedAtLayout=sum(r["changed"] for r in present),
                changedSinceToken=sum(r["lastChanged"] for r in present),
                active=None, formed=None)


def run(root, output, first, pin):
    require(not output.exists(), "Choose a new report")
    plan = verify_plan(root, first, pin)
    runs, rows = {}, {arm: [] for arm in trial.ARMS}
    for group in plan["blocks"]:
        seeds = list(range(group["start"], group["start"]+group["games"]))
        for arm in trial.ARMS:
            folder = root / group["id"] / arm
            summary = summarize(folder)
            require(summary["seeds"] == seeds and summary["seats"] == len(seeds)*4
                    and summary["lastChanged"] is not None
                    and [r["seed"] for r in summary["rows"]] == seeds
                    and all(r["seat"] == 0 for r in summary["rows"]), "Unexpected board seats")
            rows[arm].extend(summary["rows"])
            runs[group["id"] + "/" + arm] = dict(
                frames=summary["frames"], seats=summary["seats"],
                hashes={k: digest(folder / k) for k in
                        ("boards.jsonl", "games.json", "plan.json", "ti.i16", "round.i16", "tn.u8")})
    results = {arm: totals(rs) for arm, rs in rows.items()}
    save(output, dict(plan=pin, round=14, band="band_bonus", offline=True, verifiedLive=False,
                      deviceInputs=0, deployed=False, totals=results, sources=runs, rows=rows))
    print(results)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--first", type=int, required=True)
    parser.add_argument("--pin", required=True)
    args = parser.parse_args()
    run(args.root.resolve(), args.output.resolve(), args.first, args.pin)
