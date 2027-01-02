"""Continue the frozen development series after a first-step net debit conflict.

Preserve the original forecast and every completed arm. Never retry a payment
or let an unexplained balance authorize a refresh. Only runs the simulator.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_course_replay as replay
from ark_course_replay import MATCH, digest, require, seal, second

FORECAST = "b2c488d834807ed2a6bbd1a93f739901375dd0899e4f3b645fcb2c262efc35b6"


def observed(folder, q):
    # First receipt and the next current observation only. No settlement
    # information is used to decide whether a second change is legal.
    step = q["step"]
    import json
    prefix = []
    with (folder/"engine.log").open("rb") as log:
        for line in log:
            if line.startswith(b"ARK_SEAT "):
                row = json.loads(line[9:])
                if row["step"] == step and row["point"] in ("before", "after"):
                    prefix.append(row)
                    if row["point"] == "after":
                        break
    before, after = prefix
    require(before["point"] == "before" and before["gold"] == q["gold"] and after["ok"] is True
            and after["sold"] == before["sold"] and all(r["seed"] == q["seed"] and r["round"] == 10
            and json.loads(r["act"]) == dict(kind="buy", idx=q["changed"]["slot"]) for r in prefix),
            "Wrong first receipt")
    if after["gold"] != q["gold"]-q["price"]:
        return dict(step=None, refresh=False, debitConflict=dict(before=before["gold"], after=after["gold"],
                                                                 price=q["price"]))
    return replay.follow(folder, q)


def run(base, verify, jobs):
    root, plan, actors, forecasts, pin = replay.prepare(base, "verify")
    require(pin == FORECAST, "Cannot change frozen first choices")
    record = dict(forecasts=pin, resume=digest(Path(__file__)), reason="net debit differs from price",
                  handling="retain simulated continuation, no second intervention, reject promotion")
    seal(root/"resume.json", record, not verify and not (root/"resume.json").exists())

    def execute(q):
        seed = q["seed"]
        row = dict(seed=seed, fallback=[])
        step = None
        for side in replay.SIDES:
            if side == "refresh":
                first = root/"changed"/str(seed)
                info = row["decision"] = observed(first, q)
                path = first/"second.json"
                seal(path, info, not verify and not path.exists())
                if not info["refresh"]:
                    break
                step = info["step"]
            folder = root/side/str(seed)
            spec = replay.spec(root, plan, actors, q, side, step)
            if not verify and not folder.exists():
                second.guard.collect.run(folder, spec)
            MATCH(second.guard.read(folder/"plan.json"), spec, "Unbound replay")
            if step:
                n = second.check(folder, dict(first=q, second=step), side)
            else:
                n = second.first.collect.check_launch(folder, None if side == "original"
                                                      else second.first.collect.label(q))
            if n:
                row["fallback"].append(side)
        return row

    tasks = [replay.point(t) for t in forecasts if t["status"] == "replay"]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = []
        for i, row in enumerate(pool.map(execute, tasks), 1):
            rows.append(row)
            if i % 20 == 0 or i == len(tasks):
                print(i, flush=True)
    done = root/"complete.json"
    print(seal(done, dict(forecasts=pin, rows=rows), not verify and not done.exists()))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--jobs", type=int, choices=range(1, 13), default=6)
    args = parser.parse_args()
    run(args.base.resolve(), args.verify, args.jobs)
