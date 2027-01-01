"""Collect all 102 R12 last-copy cases from the pinned training branch."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from math import ceil
from pathlib import Path
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_buy_keep as keep
import ark_buy_retain as retain
import ark_buy_retain_build as engine
from ark_buy_keep import audit, branch, collect, digest, read, require

OLD = "b12422d8317895e9e1cd66d8c40b340531bb62e40bbd5f01901895407f931756"
REPORT = "9364fe03373e1246c90752a8bc2173102cd9ff5e74e4e777fe1fc81d4cab52a4"


def schedule(train, prior, once):
    require(digest(once / "frozen.json") == OLD, "Expected the R12 training schedule")
    pinned = read(once / "frozen.json")
    tasks, omitted = keep.schedule(train, prior)
    audit.match([tasks, omitted], [pinned["tasks"], pinned["noLastSaleR12"]], "Different initial sales")
    return [{k: t[k] for k in ("seed", "first", "code", "family", "slot")} for t in tasks]


def summarize(values):
    seq = sorted(values)
    if not seq:
        return dict(n=0)
    return dict(n=len(seq), total=sum(seq), minimum=seq[0], median=seq[(len(seq)-1)//2],
                p95=seq[ceil(.95*len(seq))-1], maximum=seq[-1])


def decisions(rows, rnd):
    current = [r["rounds"][rnd] for r in rows if r["rounds"][rnd]["reached"]]
    def paired(key):
        pairs = [(r["base"][key]["rounds"][rnd], r["rounds"][rnd]) for r in rows
                 if r["rounds"][rnd]["reached"] and r["base"][key]["rounds"][rnd]["reached"]]
        return dict(reached=sum(r["base"][key]["rounds"][rnd]["reached"] for r in rows),
                    fielded=sum(r["base"][key]["rounds"][rnd]["fielded"] is True for r in rows),
                    paired=len(pairs), gained=sum(b["fielded"] and not a["fielded"] for a,b in pairs),
                    lost=sum(a["fielded"] and not b["fielded"] for a,b in pairs),
                    extraSteps=summarize(b["steps"]-a["steps"] for a,b in pairs),
                    extraCores=sum(b["cores"]-a["cores"] for a,b in pairs))

    return dict(reached=len(current), held=sum(q["owned"] > 0 for q in current),
                fielded=sum(q["fielded"] for q in current), elite=sum(q["elite"] for q in current),
                layoutLoss=sum(bool(q["uid"]["pre"]) and not q["uid"]["layout"] for q in current),
                cleanupLoss=sum(bool(q["uid"]["layout"]) and not q["uid"]["cleanup"] for q in current),
                tailLoss=sum(bool(q["uid"]["cleanup"]) and not q["uid"]["end"] for q in current),
                blocked=summarize(q["blocked"] for q in current),
                steps=summarize(q["steps"] for q in current),
                decisionNs=summarize(q["decisionNs"] for q in current),
                guardNs=summarize(q["guardNs"] for q in current),
                comparisons={k: paired(k) for k in ("refresh", "buy", "keep")})


def results(rows):
    changes = [e for r in rows for e in r["changes"][1:]]
    rounds = [x for r in rows for x in r["rounds"].values() if x["reached"]]
    def outcome(key):
        def against(k):
            gains = [r["seed"] for r in rows if r["team"][key] and not r["base"][k][key]]
            losses = [r["seed"] for r in rows if r["base"][k][key] and not r["team"][key]]
            return dict(total=sum(r["base"][k][key] for r in rows), gains=gains, losses=losses)
        return dict(total=sum(r["team"][key] for r in rows),
                    comparisons={k: against(k) for k in ("refresh", "buy", "keep")})
    return dict(total=len(rows), blocks=len(changes), repeated=sum(len(r["changes"]) > 2 for r in rows),
                byKind=dict(Counter(e["kind"] for e in changes)),
                nonLastSales=sum(len(r["otherSales"]) for r in rows),
                immediatelyHeld=sum(c["held"] for c in changes),
                sameUid=sum(r["purchased"] == r["changes"][1]["uid"] for r in rows),
                changedUid=sum(len({e["uid"] for e in r["changes"][1:]}) > 1 for r in rows),
                failures=sum(x["failures"] for x in rounds), ended=sum(x["ended"] for x in rounds),
                capHits=sum(x["hitLimit"] for x in rounds), capped=sum(x["capped"] for x in rounds),
                aborted=sum(x["aborted"] for x in rounds), preparations=len(rounds),
                guardNs=summarize(c["ns"] for c in changes),
                decisionNsAtBlock=summarize(c["decisionNs"] for c in changes),
                extraGuardNs=summarize(sum(c["ns"] for c in r["changes"][2:]) for r in rows),
                maxRun=summarize(r["longest"] for r in rows),
                wallNs=summarize(r["duration"]["wallNs"] for r in rows),
                engineSeconds={k:summarize(r["seconds"][k] for r in rows)
                               for k in ("refresh","buy","keep","retain")},
                rounds={k:decisions(rows,k) for k in ("12","13","14")},
                team={k:outcome(k) for k in ("win","hid","hcl")})


def longest(changes):
    """Consecutive blocked decisions for exactly the same UID in one preparation."""
    prev, count, peak = None, 0, 0
    for e in changes:
        key = (e["round"], e["uid"], e["step"])
        count = count+1 if prev == key else 1
        peak = max(peak,count)
        prev = (e["round"], e["uid"], e["step"]+1)
    return peak


def case(train, prior, once, out, task, baseline):
    import numpy as np
    s = task["seed"]
    home, buy, one, dst = train/str(s), prior/"buy"/str(s), once/str(s), out/str(s)
    row = retain.verify(task, buy, dst, home)
    require(len(row["changes"]) >= 2 and row["changes"][1]["uid"] == baseline["proposed"]
            and row["purchased"] == baseline["purchased"], "Mismatch with first intervention UID")
    bands = read(home/"plan.json")["settings"]["ECON_COOP_BANDS"].split(",")
    marks = tuple((e["step"], e["expected"], e["alternative"]) for e in row["changes"])
    audit.check_log(one, 1)
    previous, x = audit.trajectory(one, [s], bands, np, changes=marks[:2])
    current, y = audit.trajectory(dst, [s], bands, np, changes=marks)
    retain.prefix(x[s][1], y[s][1], row["changes"][2:])
    audit.check_peers(previous, current, previous.games, current.games,
                      row["changes"][2]["round"] if len(marks) > 2 else 16)
    original = keep.raw(one, b"ARK_KEEP ")
    require(len(original) == 2, "Missing single-protection receipts")
    for event, applied in zip(original, keep.raw(dst, b"ARK_RETAIN ")[:2], strict=True):
        audit.match(event, {k: applied[k] for k in event}, "Mismatched initial choice")
    base = {k: baseline[k] for k in ("refresh", "buy", "keep")}
    seconds = {}
    for k, folder in (("refresh",home), ("buy",buy), ("keep",one), ("retain",dst)):
        seconds[k] = json.loads((folder/"engine.log").read_bytes().splitlines()[-1])["sec"]
        if k != "retain":
            audit.match(branch.team(read(folder/"games.json")["games"], s)[1],
                        {field:base[k][field] for field in ("win","hid","hcl")}, "Wrong historical outcome")
    return dict(**row, base=base, duration=read(dst/"duration.json"), seconds=seconds,
                longest=longest(row["changes"][1:]))


def report(train, prior, once, out, tasks, write):
    require(digest(once/"report.json") == REPORT, "Changed single-intervention evidence")
    saved = read(once/"report.json")
    require(saved["frozen"] == OLD and [q["seed"] for q in saved["cases"]] ==
            [t["seed"] for t in tasks], "Different original cohort")
    rows = [case(train, prior, once, out, task, baseline)
            for task, baseline in zip(tasks, saved["cases"], strict=True)]
    data = dict(trainingOnly=True, verifiedLive=False, manifest=digest(out/"frozen.json"),
                original=REPORT, summary=results(rows), cases=rows)
    if write and not (out/"report.json").exists():
        branch.save(out/"report.json", data)
    audit.match(read(out/"report.json"), data, "Changed audit results")
    print(json.dumps(data["summary"], indent=2))


def run(train, prior, once, out, mode, jobs):
    require(jobs in (1, 2, 3), "Too many simulation workers")
    tasks = schedule(train, prior, once)
    exe = engine.build(verify=True)
    sha = digest(exe)
    frozen = dict(trainingOnly=True, origin=OLD, engine=sha, tasks=tasks, deviceInputs=0,
                  endRound=14, seat=0, cap=retain.CAP)
    if mode == "launch":
        out.mkdir(parents=True, exist_ok=False)
        branch.save(out / "frozen.json", frozen)
    audit.match(read(out / "frozen.json"), frozen, "Changed experiment")
    print("Frozen", len(tasks), digest(out / "frozen.json"), flush=True)

    def one(task):
        dst = out / str(task["seed"])
        spec = retain.invocation(train, dst, exe, sha, task)
        if mode == "launch" or (mode == "resume" and not dst.exists()):
            start = perf_counter_ns()
            collect.run(dst, spec)
            branch.save(dst / "duration.json", dict(wallNs=perf_counter_ns() - start, jobs=jobs))
        audit.match(read(dst / "plan.json"), spec, "Wrong replay settings")
        audit.check_log(dst, 1)
        require(len(keep.raw(dst, b"ARK_RETAIN ")) >= 2, "Missing initial retention")

    one(tasks[0])
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for n, _ in enumerate(pool.map(one, tasks[1:]), 2):
            if n % 10 == 0 or n == len(tasks):
                print("Checked", n, flush=True)
    if mode in ("launch", "resume"):
        print("Collection complete. Run --report to audit choices and outcomes.")
    else:
        report(train, prior, once, out, tasks, mode == "report")


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    for name in ("train", "prior", "once", "out"):
        cli.add_argument(name, type=Path)
    modes = cli.add_mutually_exclusive_group()
    for name in ("launch", "resume", "report"):
        modes.add_argument("--" + name, dest="mode", action="store_const", const=name)
    cli.add_argument("--jobs", type=int, choices=(1, 2, 3), default=2)
    args = cli.parse_args()
    run(args.train.resolve(), args.prior.resolve(), args.once.resolve(), args.out.resolve(), args.mode, args.jobs)
