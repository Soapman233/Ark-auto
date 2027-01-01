"""Training-only replay of the first capacity-dependent mimic use per prior branch."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import accumulate
from math import isfinite
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_mimic_build as engine
import ark_overflow_mimic as diagnostic
import ark_overflow_review as review
import ark_overflow_trial as original
from ark_overflow_trial import _inputs, audit, collect, digest, expansion, read, require, retain

PARENT = "f33bb9be9f8eb96d2bd2b50d56ba635baae0820ef74bee00f3e759a8f74c5ac0"
ITEM = 92


def warning(inputs, family, j):
    ti, _, kinds, _, _, _, items, _ = inputs
    if kinds[j] != 8:
        return None
    if items[j] != ITEM:
        return original.warning(inputs, family, j)
    detail = diagnostic.decision(inputs, j, family)
    if detail["category"] != "check-space":
        return None
    code, = [u[1] for u in ti if u[0] == 1 and u[1] in family]
    return dict(room=detail["room"], temp=detail["temp"], code=code, item=ITEM, grant=1)


def alternate(inputs, family):
    kinds, scores = inputs[2], inputs[5]
    require(kinds.count(0) == 1 and len(kinds) == len(scores) and all(map(isfinite, scores)),
            "Missing End or scores")
    return max((j for j, kind in enumerate(kinds) if 0 <= kind <= 8 and kind != 2
                and not warning(inputs, family, j)), key=scores.__getitem__)


def first(folder, task):
    """Use the prior simulator's *final* choice, including fallback after another item."""
    off = list(accumulate((k for k, in struct.iter_unpack("<i", (folder/"kc.i32").read_bytes())), initial=0))
    picked = (folder/"a.i16").read_bytes()
    rounds = (folder/"round.i16").read_bytes()
    kinds, items = (folder/"ct.u8").read_bytes(), (folder/"cI.u16").read_bytes()
    previous = task["first"]["round"]
    for i in range(task["first"]["step"] + 1, len(off)-1):
        rnd, = struct.unpack_from("<h", rounds, 2*i)
        if rnd < previous or rnd > 14:
            break
        previous = rnd
        j, = struct.unpack_from("<h", picked, 2*i)
        k = off[i] + j
        require(off[i] <= k < off[i+1], "Invalid old choice")
        if kinds[k] != 8 or struct.unpack_from("<H", items, 2*k)[0] != ITEM:
            continue
        data = _inputs(folder, i)
        alert = warning(data, task["family"], j)
        if alert:
            return dict(step=i, round=rnd, count=len(data[2]), expected=j,
                        alternative=alternate(data, task["family"]), risk=alert)
    return None


def source(batch, row):
    if row["priorChange"]:
        return original.destination(batch/"overflow", row)
    return batch/row["group"]/str(row["task"]["seed"])


def schedule(batch):
    root = batch/"overflow"
    require(digest(root/"frozen.json") == PARENT and digest(root/"report.json") == diagnostic.TRIAL,
            "Expected the pinned 232 + 102 training trials")
    plan = read(root/"frozen.json")
    require(plan["trainingOnly"] and not plan["verifiedLive"] and not plan["deviceInputs"],
            "Only training trajectories")
    rows = []
    for entry in plan["rows"]:
        t = entry["task"]
        retain.validate(t)
        require(entry["group"] in original.TRAINING, "Foreign group")
        row = dict(group=entry["group"], task=t, priorChange=entry["change"] is not None)
        rows.append(dict(row, change=first(source(batch, row),t)))
    require(Counter(r["group"] for r in rows) == {"retain-early":232, "retain/replay":102}
            and len({(r["group"],r["task"]["seed"]) for r in rows}) == 334, "Wrong scope")
    return rows


def run(batch, out, mode, jobs):
    require(jobs in (1, 2), "At most two simulation workers")
    rows = schedule(batch)
    exe = engine.build(verify=True)
    sha = digest(exe)
    plan = dict(rows=rows, engine=sha, source=PARENT, script=digest(Path(__file__)),
                trainingOnly=True, verifiedLive=False, deviceInputs=0)
    if mode == "launch":
        out.mkdir(parents=True, exist_ok=False)
    expansion.seal(out/"frozen.json", plan, mode)
    todo = [r for r in rows if r["change"] is not None]
    print("First differing decisions", len(todo), "of", len(rows), flush=True)

    def one(r):
        dst = original.destination(out, r)
        spec = original.invocation(source(batch, r), dst, exe, sha, r["task"])
        if mode == "launch" or (mode == "resume" and not dst.exists()):
            collect.run(dst, spec)
        audit.match(read(dst/"plan.json"), spec, "Changed simulation plan")
        audit.check_log(dst, 1)
        print("Complete", r["group"], r["task"]["seed"], flush=True)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(one, todo))
    return rows


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("batch", type=Path)
    cli.add_argument("out", type=Path)
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--launch", dest="mode", action="store_const", const="launch")
    modes.add_argument("--resume", dest="mode", action="store_const", const="resume")
    cli.add_argument("--jobs", type=int, choices=(1,2), default=2)
    args = cli.parse_args()
    run(args.batch.resolve(), args.out.resolve(), args.mode or "verify", args.jobs)
