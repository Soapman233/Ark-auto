"""Measure offline specialist scoring and command planning on archived N20 decisions."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent))
import squad_commands as ops


def summarize(times):
    times = sorted(times)
    ops.require(bool(times), "no observations")
    return {"n": len(times), "p50Ms": round(median(times)/1e6, 6),
            "p95Ms": round(times[math.ceil(len(times)*.95)-1]/1e6, 6),
            "maxMs": round(times[-1]/1e6, 6)}


def measure(folder, phase):
    packaged = ops.ROOT != ops.PACKAGE
    model = (ops.PACKAGE / "client/data/lab" if packaged else folder) / "model.json"
    plan = ops.read(folder / (phase + ".json"))
    trace = ops.read(folder / (phase + "-trace.json"))
    ops.require(plan["model"] == trace["modelSha256"] == sha256(model.read_bytes()).hexdigest(), "wrong model")
    session = ops.desktop_specialist.OfflineSpecialist()
    start = perf_counter_ns()
    session.select(model)
    loaded = perf_counter_ns() - start
    probes, cases = [], []
    for f in sorted((folder / "rows").glob(phase + "-*.json")):
        row = ops.read(f)
        learned = row["out"]["learned"]
        if learned["first"]:
            args = (row["id"], learned["first"]["x"])
            ops.require(session.probe(*args)["take"] == bool(learned["changes"]), "choice differs")
            probes.append(args)
    for r in trace["rows"]:
        file = folder / "rows" / (r["key"] + ".json")
        ops.require(sha256(file.read_bytes()).hexdigest() == r["originalSha256"], "row hash mismatch")
        stage = ops.read(file)["out"]["learned"]["opening"]["stage"]
        for e in r["commands"]:
            cmd = e["command"]
            args = (cmd["candidate"], cmd["own"], stage, e["r"])
            cases.append((args, ops.command(*args)))
    score, decode = [], []
    for _ in range(20):
        for args in probes:
            start = perf_counter_ns()
            session.probe(*args)
            score.append(perf_counter_ns() - start)
        for args, expected in cases:
            start = perf_counter_ns()
            value = ops.command(*args)
            decode.append(perf_counter_ns() - start)
            ops.require(value == expected, "non-deterministic command")
    return {"batch": plan["id"], "phase": phase, "modelSha256": plan["model"], "packaged": packaged,
            "loadMs": round(loaded/1e6, 4), "probes": len(probes), "commands": len(cases),
            "score": summarize(score), "command": summarize(decode), "live": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("phase", nargs="?", default="valid", choices=("valid", "test"))
    args = parser.parse_args()
    result = measure(args.folder, args.phase)
    name = args.phase + ("-package" if result["packaged"] else "") + "-bench.json"
    (args.folder / name).write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    print(json.dumps(result))
